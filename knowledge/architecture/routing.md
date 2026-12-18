---
type: Subsystem Design
title: Monty Routing
description: AST-based Monty compatibility detection and transparent Monty-to-Container routing.
tags:
  - backyard
  - routing
  - monty
---

# Monty Routing

The unified `Sandbox` decides per-call which backend executes the code. Routing is a
pure AST analysis — incompatibility is detected *before* execution, so Monty is never
tasked with code it cannot run.

## Target resolution

`Sandbox._resolve_target_type(code)` returns `(target_type, ast_tree)`:

| Configuration | Behavior |
|---|---|
| `sandbox_type="container"` | Always the container |
| already running on the container | Container (conversion is one-way per session unless explicit `convert()`) |
| `sandbox_type="monty"` | Monty, or raise `SandboxNotSupportedError` on incompatible code |
| `sandbox_type="auto"` (default) | `_can_run_in_monty(code)` decides; incompatible → container |

The parsed AST is returned with the decision and reused downstream (dependency
detection, async-mode checks) to avoid re-parsing.

## Compatibility checks (`_can_run_in_monty`)

1. **Line length** — any line longer than 65,535 characters → container (Monty limit).
2. **Syntax parse** — if `ast.parse()` raises `SyntaxError`, the code is treated as
   Monty-compatible so the error is reported naturally at execution time.
3. **Imports** — any top-level import not in `MONTY_SUPPORTED_MODULES` → container.
   As of `pydantic-monty` `1.7.0`, the supported set includes `annotationlib`,
   `asyncio`, `base64`, `binascii`, `bisect`, `collections`, `colorsys`, `copy`,
   `csv`, `dataclasses`, `datetime`, `decimal`, `fnmatch`, `functools`, `hashlib`,
   `itertools`, `json`, `keyword`, `math`, `os`, `pathlib`, `posixpath`, `random`,
   `re`, `stat`, `statistics`, `sys`, `time`, `tomllib`, `typing`, and `unicodedata`.
4. **Features** — `ast.Delete` (`del` statements), `ast.AsyncWith`/`ast.AsyncFor`,
   `ast.Yield`/`ast.YieldFrom`, `ast.TryStar` (exception groups), and
   `ast.TypeAlias` (PEP 695) → container. Pattern matching (`ast.Match`), class
   definitions, class inheritance from sandbox classes, class/function
   decorators, and native `@dataclass` are supported by Monty 1.7 and stay in
   Monty; explicit metaclasses (`class C(metaclass=M)`) and method decorators
   (`@classmethod`/`@staticmethod`/`@property`) still route to the container.

```python
MONTY_SUPPORTED_MODULES = {
    "annotationlib", "asyncio", "base64", "binascii", "bisect", "collections",
    "colorsys", "copy", "csv", "dataclasses", "datetime", "decimal", "fnmatch",
    "functools", "hashlib", "itertools", "json", "keyword", "math", "os",
    "pathlib", "posixpath", "random", "re", "stat", "statistics", "sys", "time",
    "tomllib", "typing", "unicodedata",
}
```

Only the root module name is considered (`import numpy.linalg` checks `numpy`).

## Upgrade flow

When `sandbox_type="auto"` and the code is Monty-incompatible:

1. If replaying the session would be unsafe — it has file changes, prior code
   used `external_functions`, or prior code received wrapped host objects —
   conversion is **blocked** with `SandboxNotSupportedError`. Replaying would
   duplicate file side effects, re-invoke host functions, or lose host-object
   identity. The caller must start fresh (`sandbox.clear()`) or use
   `Sandbox(sandbox_type="container")`.
2. Lazy-create the `ContainerSandbox` (if not already created).
3. Set the active type to `CONTAINER` and clear the Monty REPL.
4. Replay the internal replay log on the container (see
   [History Replay](history-replay.md)).
5. Execute the current code on the container.

```mermaid
flowchart TD
    A["run(code)"] --> B{"monty-compatible?"}
    B -->|yes| C["MontySandbox"]
    B -->|no| D{"replay unsafe? (file changes, host calls, wrapped objects)"}
    D -->|yes| E["SandboxNotSupportedError"]
    D -->|no| F["create container + replay history"]
    F --> G["ContainerSandbox"]
```

## Explicit conversion

- `convert(SandboxType.CONTAINER)` — upgrade now, regardless of the current code.
- `convert(SandboxType.MONTY, force=False)` — converts back only if every history entry
  is Monty-compatible; otherwise raises `SandboxNotSupportedError` suggesting
  `force=True`, which clears history and converts.
- `convert(SandboxType.AUTO)` — returns to auto-routing without converting the active
  backend (an already-active container stays active).
- Async variants: `convert_async()`, `grant_write_access_async()`, etc.

## Design rationale

- Incompatibility is detected at the AST level, not at runtime, so the upgrade happens
  *before* any partial execution corrupts state.
- The internal replay log records every cell that began executing, including
  cells that raised an ordinary Python error after mutating state, so the
  upgrade reproduces REPL state faithfully. The public `Sandbox.history`
  remains successful-only; entries retain their full `SandboxInput` for replay.
- The container is created lazily so `Sandbox()` construction never spawns an eager
  runtime-detection subprocess.

## See also

- [Dual-Backend Architecture](dual-backend.md) — why routing exists
- [History Replay](history-replay.md) — the replay step in the upgrade flow
- [MontySandbox](../execution/monty-sandbox.md) — what Monty supports and why
- [Limitations](../operations/limitations.md) — Monty's feature boundaries
