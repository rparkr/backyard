---
type: Interface Contract
title: Sandbox API
description: The unified public API: constructor, execution methods, conversion, lifecycle, and data types.
tags:
  - backyard
  - api
  - interface
---

# Sandbox API

`Sandbox` is the primary entry point for the library. It exposes a single, backend-agnostic
interface so callers never need to know whether code runs in Monty or a container.

## Construction

```python
from backyard import Sandbox

sb = Sandbox(
    max_duration_sec=10.0,        # per-call time limit (default 10.0)
    max_memory_mb=128,            # memory limit in MB (default 128)
    max_cpus=1.0,                 # container only
    enable_network=False,         # container only
    enable_package_cache=False,   # container only
    tmpfs_size_mb=16,             # container only; size of in-memory /tmp
    image_name=None,              # container only; defaults to "backyard-sandbox"
    workspace=None,               # dirs/files mounted into the sandbox
    sandbox_type="auto",          # "auto" | "monty" | "container"
    readonly=False,               # start in read-only mode
    max_output_bytes=10 * 1024**2,  # daemon response truncation threshold
    progress_callback=None,       # history replay progress callback
)
```

Every parameter can also be set via a `BACKYARD_*` environment variable
(e.g. `BACKYARD_MAX_MEMORY_MB=256`). Precedence: explicit argument → env var → default.
The `BACKYARD_SANDBOX_TYPE` env var accepts `auto`, `monty`, or `container`.

## Execution

- `run(code, **kwargs) -> SandboxExecution` — synchronous execution of one code block.
- `run_async(code, **kwargs) -> SandboxExecution` — async execution for non-blocking use
  in async agent harnesses.

Example:

```python
with Sandbox() as sb:
    res = sb.run("x = 16; x ** 2")
    print(res.result)     # 256
    res = sb.run("x + 1") # state persists across calls
    print(res.result)     # 257
    res = sb.run("import numpy; numpy.__version__")  # auto-converts to container
```

### Keyword arguments forwarded to backends

| kwarg | Monty | Container |
|---|---|---|
| `env_vars` | applied to the OS access layer | sent to the daemon |
| `external_functions` | injected callables (host-side execution) | serialized source executed in the daemon |
| `inputs` (named kwargs like `x=1`) | injected into the session namespace | sent as `inputs` to the daemon |
| `dependencies` | ignored | PyPI packages to install |
| `type_check`, `type_check_stubs`, `dataclass_registry` | supported | silently ignored |
| `max_duration_sec` / `max_memory_mb` | per-call overrides (memory only; duration is pool-level, see [MontySandbox](../execution/monty-sandbox.md)) | duration overrides; memory ignored with a warning |

## Backend selection and conversion

- `sandbox_type="auto"` (default) — starts on Monty, converts to the container when code
  requires unsupported features. See [Monty Routing](routing.md).
- `sandbox_type="container"` — starts on the container directly.
- `sandbox_type="monty"` — Monty only; incompatible code raises `SandboxNotSupportedError`.

Explicit conversion: `sb.convert(SandboxType.CONTAINER)` or
`sb.convert(SandboxType.MONTY, force=True)` (with async variants). Converting to Monty
checks that history is Monty-compatible; `force=True` clears incompatible history.
`active_sandbox_type` reports the backend currently in use.

## Lifecycle and helpers

- `clear()` — resets state and history; closes the container.
- `reset_session()` — lightweight reset that keeps the running container alive (sends a
  daemon `reset`).
- `ping() -> bool` — daemon health check (always `True` for Monty).
- `update_resource_limits(memory_mb=None, cpus=None)` — live limit changes.
- `install_packages(packages) -> InstallResult` — requires the container backend;
  raises `SandboxNotSupportedError` in Monty mode.
- Context manager support: `with Sandbox() as sb:` and `async with Sandbox() as sb:`.
- Config properties with getters/setters: `max_duration_sec`, `max_memory_mb`,
  `max_cpus`, `enable_network`, `enable_package_cache`, `image_name`, `workspace`,
  `readonly`.

## Data types

### `SandboxExecution`

The result of one code execution. Key fields:

| Field | Meaning |
|---|---|
| `stdout`, `stderr` | Captured output |
| `errors` | List of `SandboxError` (or `None`) |
| `result` | The evaluated value of the last expression |
| `exit_code` | 124 = timeout, 137 = memory limit, 1 = error, 0 = success |
| `timed_out`, `memory_limit_hit` | Resource-limit flags |
| `is_valid_python` | Whether the code parsed |
| `file_changes` | `FileChanges` for the execution (workspace only) |
| `rich_outputs` | `RichOutput` list (e.g. plots/HTML) |
| `files` | `MemoryFile`s created in Monty |
| `duration_sec` | Wall-clock duration |
| `inputs` | The `SandboxInput` that produced this execution |

`success` is a computed property: `exit_code == 0` and not timed out, not over memory,
no errors, and valid Python. `failed` is its negation. Only successful executions are
appended to `Sandbox.history` (see [History Replay](history-replay.md)).

### `SandboxInput`

Captures everything needed to re-run a block: `code`, `env_vars`, `input_files`,
`dependencies`, `external_functions`, `inputs`, `type_check`, `type_check_stubs`,
`dataclass_registry`, plus per-call `max_duration_sec` / `max_memory_mb` overrides.
History entries preserve their `SandboxInput` so replay can rebuild the exact call.

### Other types

- `SandboxConfig` — constructor-style settings dataclass shared by both backends
  (includes Monty-only `max_recursion_depth`).
- `SandboxType` — `AUTO` | `MONTY` | `CONTAINER`.
- `FileChanges` / `FileChange` — added/modified/deleted files with timestamps;
  `FileChanges.merge()` collapses a list into the latest state per path.
- `RichOutput(mime_type, content)` — raw text or base64 media from the sandbox.
- `InstallResult(success, output, error)` — package installation outcome.

## See also

- [Dual-Backend Architecture](dual-backend.md) — the design behind this API
- [Error Hierarchy](errors.md) — exceptions raised by these methods
- [Monty Routing](routing.md) — how `sandbox_type` drives backend selection
- [History Replay](history-replay.md) — `progress_callback` semantics
- [Read-Only Mode](read-only-mode.md) — `readonly` / `grant_write_access` / `revoke_write_access`
- [Settings Panel](../user-interface/settings-panel.md) — how the TUI edits these settings
