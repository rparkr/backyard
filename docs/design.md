# Design Decisions

This document explains the key architectural decisions made while building Backyard. For full design specifications, see [`openspec/specs/`](https://github.com/rparkr/backyard/tree/main/openspec/specs).

## Architecture

```mermaid
flowchart
    subgraph Host["Host Process"]
        A["Client Code"] --> B["Sandbox"]
        B --> C["Monty Sandbox"]
    end
    subgraph Container["Container"]
        subgraph Daemon["Daemon"]
            D["SandboxShell<br/>(persistent namespace)"]
            E["/tmp/sandbox.sock"]
            D --- E
        end
    end
    B -- "docker exec" --> D
    D -- "stdout" --> B
```

## Key decisions

### Why `docker exec` + Unix socket instead of TCP/HTTP?

- **Network isolation**: TCP requires port mapping (`-p` flag), which breaks `--network none`. Unix sockets are filesystem-based and work with full network isolation.
- **Cross-platform portability**: `docker exec` works identically on Linux, macOS, and Windows. Bind-mounted Unix sockets work only on Linux/macOS/Windows+WSL2.
- **No ports to manage**: Eliminates port conflicts and port-scanning attack surface.
- **Simple protocol**: Newline-delimited JSON over a Unix socket — no HTTP parsing overhead.

### Why was IPython replaced with a stdlib-only shell?

The original daemon used IPython's `InteractiveShell`, but this pulled in ~55 MB of unnecessary dependencies (jedi 31MB, pygments 9.7MB, prompt_toolkit 3.9MB, etc.) in a headless container that never uses autocompletion, syntax highlighting, or terminal UI. The image shrank from **265 MB to 178 MB** (87 MB saved).

Only 5 IPython features were actually needed, all replicable with stdlib:

1. Stateful execution via `exec()` in a persistent dict
2. Result capture via `ast.parse` expression detection + `eval()`
3. Incomplete input detection via `SyntaxError` classification
4. Namespace injection via `user_ns`/`user_global_ns` dicts
5. Stdout/stderr separation via `contextlib.redirect_stdout`/`redirect_stderr`

### Why was batch execution removed?

Batch execution was an artifact of the sandbox's original purpose — supporting concurrent rollouts for GRPO training with RLVR. When repurposed for coding agents, single-cell execution simplified the API and eliminated complexity in error handling and response ordering.

### Why `uv` for package management?

- 10-100x faster than `pip` for package installation
- Reproducible installations
- Single binary tool, no Python dependency
- Caching via named volumes persists across container restarts

### Why stateful execution?

AI agents need to execute code incrementally — defining variables, importing libraries, and defining functions in one cell, then using them in subsequent cells. This mirrors the Jupyter notebook workflow.

### Why the Monty → Container conversion path?

- **Efficiency by default**: Monty is fast (no container overhead) for ~90% of common code
- **Transparent conversion**: History replay restores state on the new backend seamlessly
- **Lazy initialization**: Container is created only when needed, avoiding eager `subprocess` calls
- **Safety guard**: Auto-conversion is blocked when file changes exist, preventing duplicate side effects

The `sandbox_type` parameter (`"auto"`, `"monty"`, `"container"`) replaces the previous
`require_container` / `allow_upgrade_to_container` flags, giving a single, clear API
for backend selection. The `convert()` method replaces `upgrade_to_container()`.

### Why gVisor support?

gVisor provides an additional kernel-level sandbox between the container and the host OS. It is auto-detected and used when available — no user configuration needed.

### Why non-root user in the container?

Running container processes as root is a well-known security risk. The `sandbox` user (UID 1000) follows the principle of least privilege.

### Why read-only permissions?

AI agent safety. It ensures agents must receive explicit user permission before modifying workspace files. The design supports dynamic permission changes during active sessions.

## Security model

| Layer | Monty | Container |
|-------|-------|-----------|
| Network isolation | Not needed (no network support) | `--network none` |
| Memory limit | `ResourceLimits.max_memory` | `--memory` cgroup |
| Time limit | Pool-level `request_timeout` | `subprocess.run(timeout=...)` |
| Filesystem isolation | `RestrictedOSAccess` | Bind mounts for workspace only; host isolated by container boundary |
| Read-only mode | Blocks write ops in `dispatch()` | `ro,z` bind mount + container restart |
| Process isolation | Separate process via Rust binary | Separate container, non-root user |
| gVisor (optional) | N/A | `--runtime runsc` |

## Error handling philosophy

- Errors are captured cleanly and communicated through structured result objects (`SandboxExecution`)
- Runtime errors are formatted as `TypeName: message` (no ANSI codes, no full tracebacks)
- OOM detection via `podman inspect --format '{{.State.OOMKilled}}'`
- Timeout kills and restarts the relay process
- Exit codes follow conventions: 124 = timeout, 137 = OOM

## Testing approach

- Tests organized by backend: `tests/monty/`, `tests/container/`, `tests/test_sandbox.py`
- Session-scoped fixtures for container tests (shared containers across tests)
- Persistent relay process (avoids per-request `docker exec`)
- Edge cases covered: timed out, OOM, syntax errors, async execution, read-only mode, workspace mounts
