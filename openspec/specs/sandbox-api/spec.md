# Sandbox Unified API

## Status

Approved

## Context

The sandbox library needs a simple, unified API that AI agents can use to execute Python code safely. The API must support both the in-process Monty backend and the full-isolation container backend without exposing implementation details to the caller.

## Decision

### Single entrypoint with auto-routing

```python
class Sandbox:
    def __init__(
        self,
        max_duration_sec: float = 10.0,
        max_memory_mb: int = 128,
        max_cpus: float = 1.0,
        enable_network: bool = False,
        enable_package_cache: bool = False,
        image_name: str | None = None,
        workspace: list[Path] | None = None,
        track_file_changes: bool = False,
        require_container: bool = False,
        allow_upgrade_to_container: bool = True,
        readonly: bool = False,
    )
```

### Key API design choices

1. **`run(code, **kwargs)` → `SandboxExecution`**: Single code block execution with structured result (stdout, stderr, errors, result, file_changes, rich_outputs).
2. **`run_async(code, **kwargs)` → `SandboxExecution`**: Async version for non-blocking use in async agent harnesses.
3. **`SandboxExecution.success` property**: Combines exit_code, timed_out, memory_limit_hit, errors, and is_valid_python into a single boolean.
4. **Context manager support**: `with Sandbox() as sb:` and `async with Sandbox() as sb:` for automatic cleanup.
5. **Resource limit overrides**: Per-call `max_duration_sec` and `max_memory_mb` can override config defaults.
6. **File change tracking**: Optional `track_file_changes=True` returns `FileChanges(added, modified, deleted)`.

### Error hierarchy

```
SandboxError (base)
├── SandboxTimeoutError       # Exit code 124
├── SandboxMemoryError        # Exit code 137
├── SandboxSyntaxError
├── SandboxRuntimeError
├── SandboxNotSupportedError  # Monty incompatibility with upgrade disabled
└── SandboxPermissionError    # Write denied in read-only mode
```

### Read-only mode

The sandbox supports dynamic read-only permission switching via `grant_write_access()` / `revoke_write_access()`. In Monty mode, this uses `RestrictedOSAccess` to block write operations. In Container mode, the container is restarted with read-only mounts and history is replayed.

### Consequences

- `SandboxExecution` uses `@dataclass` with a computed `success` property.
- All kwargs are forwarded to backends; Monty-specific ones (external_functions, type_check) are silently ignored by Container.
- `dependencies` (Container) and `external_functions` (Monty) have different kwargs but serve similar purposes.
