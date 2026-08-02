---
type: Subsystem Design
title: History Replay
description: Re-issuing successful executions on a new backend to restore session state.
tags:
  - backyard
  - replay
  - state
---

# History Replay

Both backends hold state in memory (Monty session, container daemon namespaces). When the
execution context changes — backend conversion, resource-limit changes, or read-only
toggles — that state must be rebuilt by re-running the session's code in order.

## What is stored

`Sandbox.history` is a `list[SandboxExecution]` containing **only successful**
executions. Each entry retains its `SandboxInput` (`code`, `env_vars`,
`external_functions`, `inputs`, `dependencies`, per-call overrides), which is enough to
reconstruct the original call.

## When replay happens

| Trigger | New backend | Mechanics |
|---|---|---|
| Monty → Container upgrade (auto or explicit) | Container | clear Monty REPL, replay on container |
| Explicit `convert(SandboxType.MONTY)` | Monty | check compatibility first; `force=True` clears history |
| Monty resource limit change (`max_memory_mb`, `max_recursion_depth`) | Monty | session recreated from pool, replay |
| Read-only toggle in container mode | Container | container restarted with new mount flags, replay |
| Read-only toggle in Monty mode | Monty | no replay needed (flag flip only) |

## How it works

```python
async def _replay_history(self, run_fn, *, log_label) -> list[SandboxExecution]:
    for exec_result in self.history:
        kwargs = self._build_replay_kwargs(exec_result)  # env_vars, inputs,
                                                         # external_functions, dependencies
        res = await run_fn(inp.code, max_duration_sec=inp.max_duration_sec, **kwargs)
        new_history.append(res)
    return new_history
```

- Replay kwargs are rebuilt from the stored `SandboxInput`: `env_vars`,
  `external_functions`, `inputs` (named kwargs), and `dependencies`.
- The replayed results replace `Sandbox.history` (replay results are considered the
  authoritative state on the new backend).
- Replayed blocks that fail are logged as warnings but do not abort the replay.

## Progress reporting

`Sandbox` accepts a `progress_callback: ReplayProgressCallback`:

```python
ReplayProgressCallback = Callable[
    [int, int, SandboxExecution | None, ReplayPhase], None
]
# (current, total, execution, phase)
```

`ReplayPhase` is one of `"before"` (about to execute step `current`), `"after"` (step
executed), or `"complete"` (all steps replayed; `execution` is `None`). The TUI uses this
to keep the user informed during long conversions.

## Time estimation

Replay duration is estimated by summing the stored `duration_sec` values of history
entries. If the estimate exceeds 30 seconds, a warning is logged before replay starts.
This matters because replay re-executes user code — the container upgrade should not be a
silent multi-minute stall.

## Design notes

- History holds only successful executions so replay never re-raises an error that the
  caller already saw.
- Replay is what makes conversion *lossless*: variables, functions, and imports defined
  earlier in the session are available after the switch.
- Container read-only toggles reinstall previously installed packages after the
  container restart (see [Read-Only Mode](read-only-mode.md)).

## See also

- [Monty Routing](routing.md) — the upgrade flow that triggers replay
- [MontySandbox](../execution/monty-sandbox.md) — session recreation on limit change
- [Read-Only Mode](read-only-mode.md) — container restarts that replay history
- [Dual-Backend Architecture](dual-backend.md) — why state matters
