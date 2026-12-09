---
type: Reference
title: Error Hierarchy
description: SandboxError hierarchy and how backend exceptions map into typed errors.
tags:
  - backyard
  - errors
  - reference
---

# Error Hierarchy

All sandbox failures surface as `SandboxError` subclasses so callers can handle them
without inspecting backend-specific types.

```
SandboxError (base; message + optional traceback)
├── SandboxTimeoutError       # execution exceeded the time limit (exit code 124)
├── SandboxMemoryError        # execution exceeded the memory limit (exit code 137)
├── SandboxSyntaxError        # code has syntax errors
├── SandboxTypeCheckError     # Monty type checking rejected the code
├── SandboxConversionError    # a host value could not cross the Monty boundary
├── SandboxRuntimeError       # runtime errors during execution
├── SandboxNotSupportedError  # code incompatible with Monty and conversion unavailable
└── SandboxPermissionError    # write denied in read-only mode
```

`SandboxSyntaxError` is raised by the library for locally-parseable syntax errors; inside
the backends, invalid Python is generally reported as a failed `SandboxExecution`
(exit code 1, `is_valid_python=False`) rather than raised.

## Monty mapping

`MontySandbox._wrap_exception()` converts `pydantic-monty` exceptions:

| Upstream exception | Backyard error |
|---|---|
| `MontyRuntimeError` wrapping `TimeoutError` (feed limit) | `SandboxTimeoutError` |
| `MontyRuntimeError` wrapping `MemoryError` (heap limit) | `SandboxMemoryError` |
| `MontySyntaxError` | `SandboxSyntaxError` |
| `MontyTypingError` | `SandboxTypeCheckError` |
| `MontyConversionError` — value conversion failure | `SandboxConversionError` |
| `MontyCrashedError(timed_out=True)` — worker killed | `SandboxTimeoutError` |
| `MontyCrashedError(timed_out=False)` — worker crash | `SandboxRuntimeError` |
| `NotImplementedError` | `SandboxNotSupportedError` |
| any error while `readonly` is active and the inner exception is `PermissionError` (or the message matches read-only indicators) | `SandboxPermissionError` |
| anything else | `SandboxError` |

Classification uses the typed inner exception from `MontyError.exception()` and
`isinstance` checks, not message substrings, so upstream message changes cannot
misclassify errors. After a time/memory limit or a worker crash the session is
discarded: Monty's heap guarantees do not survive a limit hit. See
[MontySandbox](../execution/monty-sandbox.md).

## Container mapping

`ContainerSandbox.run_async()` converts daemon responses and transport failures:

| Condition | Backyard error |
|---|---|
| daemon reports an error (`"success": false`) | `SandboxRuntimeError` with the daemon message |
| daemon error matches read-only indicators while `readonly` is active | `SandboxPermissionError` |
| relay read times out (`subprocess.TimeoutExpired`) | `SandboxTimeoutError`, exit code 124 |
| container OOM-killed (`State.OOMKilled == true`) | `SandboxMemoryError`, exit code 137, container closed |
| unparseable daemon response (JSON decode) with OOM flag set | `SandboxMemoryError` |
| unparseable response without OOM | `SandboxError("Invalid JSON response from daemon")` |
| dependency install blocked (network and cache disabled) | `SandboxError` in `errors` with exit code 1 |

Exit codes 124 (timeout) and 137 (memory) mirror standard shell conventions.

## Read-only detection

Read-only violations are detected by string matching (`utils/files.py::is_readonly_error`)
against `"read-only"`, `"read only"`, `"errno 30"`, and `"permission denied"` — a
deliberately loose match to cover Linux, macOS, and container-runtime message variants.
See [Read-Only Mode](read-only-mode.md).

## See also

- [Sandbox API](sandbox-api.md) — where these errors are raised
- [MontySandbox](../execution/monty-sandbox.md) — upstream exception sources
- [Daemon Protocol](../execution/daemon-protocol.md) — daemon error responses
- [Read-Only Mode](read-only-mode.md) — `SandboxPermissionError` sources
- [Maintenance](../operations/maintenance.md) — how to add a new error type
