# Container Daemon & Relay Protocol

## Status

Approved

## Context

The container sandbox requires a communication mechanism between the host process and the Python daemon running inside the container. The communication must work with `--network none` for security, support cross-platform deployment, and avoid unnecessary overhead.

## Decision

### Architecture: `docker exec` + Unix socket relay

```
Host                              Container
────────────────────────────────────────────────────
ContainerSandbox
  → subprocess("docker exec -i") → relay.py
                                    → stdin (JSON-line)
                                    → stdout (JSON-line)
                                      → Unix socket connect
                                        → /tmp/sandbox.sock
                                          → daemon.py (SandboxShell)
```

### Protocol: Newline-delimited JSON over Unix socket

**Request types:**
- `{"type": "ping"}` → health check
- `{"type": "reset"}` → clear namespace
- `{"code": "...", "env_vars": {...}, "external_functions": {...}}` → execute code
- `{"packages": ["numpy"]}` → install PyPI packages via `uv pip install`

**Response format:**
```json
{"success": true, "stdout": "...", "stderr": "...", "result": null, "error": null}
```

### Why not TCP/HTTP?

| Approach | Problem |
|----------|---------|
| HTTP over TCP | Exposes TCP port, breaks `--network none`, port allocation races |
| Bind-mounted Unix socket | Fails on Windows without WSL, host→container dependency |
| **docker exec + relay** | No exposed ports, works with `--network none`, cross-platform |

### Why replace IPython with stdlib SandboxShell?

The original daemon used IPython's `InteractiveShell`, but this added ~55 MB of unnecessary dependencies (jedi, pygments, prompt_toolkit, pexpect, psutil) that were never used in a headless socket server. The replacement:

- ~279 lines of stdlib-only code
- Uses `ast.parse` + `exec()`/`eval()` in persistent namespace dicts
- Detects incomplete input via `SyntaxError` classification
- Strips ANSI codes from error messages
- Same image shrank from 265 MB to 178 MB

### Package management

- `uv pip install` inside container (10-100x faster than pip)
- Optional named volume `backyard-sandbox-uv-cache` for persistent PyPI cache
- Automatic dependency detection via AST analysis + module→PyPI name mapping
- Installed packages tracked in `installed_packages: set[str]`

### Consequences

- A relay restart is needed on timeout (OOM or hang) but the container stays alive.
- `SandboxShell` does not support syntax highlighting, tab-completion, or rich tracebacks — these are unnecessary for headless agent use.
- OOM detection uses `podman inspect --format '{{.State.OOMKilled}}'`.

### Why not JSON-RPC 2.0?

JSON-RPC 2.0 was considered but rejected for this internal protocol:

- **Only 4 message types**: ping, reset, code, packages — too simple to benefit from a formal RPC framework
- **Internal-only**: The protocol never crosses process boundaries other than docker exec; no public API or third-party consumers
- **Overhead**: JSON-RPC adds `{"jsonrpc": "2.0", "id": 1, "method": "...", "params": {...}}` scaffolding (~50 bytes per message) for no practical benefit
- **Evolvability**: If the protocol ever needs to be exposed publicly, adding a JSON-RPC 2.0 adapter layer is straightforward

**Decision**: Keep the bespoke newline-delimited JSON protocol. If external tooling or standards compliance becomes necessary, a JSON-RPC 2.0 adapter can be added as a shim without changing the daemon internals.
