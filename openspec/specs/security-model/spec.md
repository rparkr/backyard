# Security Model

## Status

Approved

## Context

The sandbox executes arbitrary Python code from AI agents. This code may be untrusted — the sandbox must prevent it from accessing or modifying resources outside its scope. Multiple layers of defense are needed for both Monty and Container backends.

## Decision

### Defense layers

| Mechanism | Monty | Container |
|-----------|-------|-----------|
| Network isolation | Not needed (network access not supported) | `--network none` |
| Memory limit | `ResourceLimits.max_memory` | `--memory` cgroup |
| CPU limit | Not supported | `--cpus` cgroup |
| Time limit | `ResourceLimits.max_duration_secs` | `subprocess.run(timeout=...)` |
| Filesystem isolation | `RestrictedOSAccess` blocks `.git`/`.venv`/`node_modules` | Bind mounts for workspace only; host isolated by container boundary |
| Read-only mode | `RestrictedOSAccess` blocks write ops | `ro,z` bind mount + container restart |
| Process isolation | Separate Rust process | Separate container with non-root user |
| gVisor (optional) | N/A | Auto-detection and use of `runsc` runtime |

### Container security

1. **Non-root user**: Container runs as `sandbox` (UID 1000), created in Dockerfile via `useradd -m sandbox` and `USER sandbox`.
2. **gVisor detection**: `check_gvisor_available()` queries the container engine for `runsc` runtime and enables it via `--runtime runsc` if available.
3. **Podman rootless support**: `--userns=keep-id` maps container UID to host UID for volume write access.
4. **Ignored directories visible**: `.git`, `.venv`, `node_modules`, `__pycache__`, `.pytest_cache`, `.mypy_cache`, `.ruff_cache` remain visible inside the container via the bind mount. They are not on `sys.path` so Python imports are unaffected. The `--tmpfs` approach was removed because podman copies the source files into tmpfs memory instead of shadowing them, causing excessive RAM usage.

### Monty security

1. **RestrictedOSAccess**: Extends `pydantic_monty.OSAccess` to intercept all filesystem operations.
2. **Read-only mode**: Blocks `write`, `unlink`, `mkdir`, `rename`, and other write operations.
3. **Ignore patterns**: Gitignore-style pattern matching hides matched files/directories (raises `FileNotFoundError`).
4. **Always-ignored set**: `ALWAYS_IGNORED = frozenset({".git", ".venv", "node_modules", "__pycache__", ...})`.

### gVisor (runsc) integration

- Automatic detection (no user configuration needed)
- Adds `--runtime runsc` to container run command
- Provides kernel-level sandbox isolation
- Falls back to default runtime if gVisor not installed

### Consequences

- Read-only mode toggling in Container mode requires a container restart (destroy → recreate with different mount flags).
- gVisor adds overhead vs native container runtime — it is used only when detected, not forced.
- Monty's `RestrictedOSAccess` cannot prevent all information disclosure (e.g., timing attacks).
- The security boundary for Container is the container itself — the daemon does not add additional restrictions.
