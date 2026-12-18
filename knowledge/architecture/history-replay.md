---
type: Subsystem Design
title: History Replay
description: Re-issuing the internal replay log on a new backend to restore session state.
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
executions, for callers. Internally, `Sandbox._replay_log` records every
execution that began running: successful cells plus cells that raised an
ordinary Python error after mutating state (assignments before an exception
persist in a REPL session). Cells that never executed (syntax, type-check, or
conversion failures) and cells stopped by a time/memory limit are excluded —
the session is discarded after a limit hit, so their partial state is gone on
both backends. Each log entry retains its `SandboxInput` (`code`, `env_vars`,
`external_functions`, `inputs`, `dependencies`, per-call overrides), which is
enough to reconstruct the original call.

## When replay happens

| Trigger | New backend | Mechanics |
|---|---|---|
| Monty → Container upgrade (auto or explicit) | Container | clear Monty REPL, replay on container |
| Explicit `convert(SandboxType.MONTY)` | Monty | check compatibility first; `force=True` clears history |
| Monty resource limit change (`max_memory_mb`, `max_recursion_depth`) | Monty | unified `Sandbox` clears the session and replays the log; a standalone `MontySandbox` instead dumps/loads the session (see [MontySandbox](../execution/monty-sandbox.md)) |
| Read-only toggle in container mode | Container | container restarted with new mount flags, replay |
| Read-only toggle in Monty mode | Monty | mounts rebuilt with the new mode on next feed; session kept |

## How it works

```python
async def _replay_history(self, run_fn, *, log_label) -> list[SandboxExecution]:
    for exec_result in self._replay_log:  # successful + failed-after-mutation cells
        kwargs = self._build_replay_kwargs(exec_result)  # env_vars, inputs,
                                                         # external_functions, dependencies
        res = await run_fn(inp.code, max_duration_sec=inp.max_duration_sec, **kwargs)
        new_history.append(res)
    return [r for r in new_history if r.success]
```

- Replay kwargs are rebuilt from the stored `SandboxInput`: `env_vars`,
  `external_functions`, `inputs` (named kwargs), and `dependencies`.
- The replayed results replace both the replay log and `Sandbox.history`
  (history keeps only the successful replay results).
- Replayed blocks that fail are logged as warnings but do not abort the replay.
- Auto-conversion (`sandbox_type="auto"`) is refused when replay would be
  unsafe: file changes, prior `external_functions` use, or wrapped host-object
  inputs. Explicit `convert()` remains available.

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

- The replay log includes failed cells that mutated state, because a REPL does
  not roll back assignments made before an exception; replaying only successes
  would silently diverge. Public `history` stays successful-only.
- Replay is what makes conversion *lossless*: variables, functions, and imports defined
  earlier in the session are available after the switch.
- Container read-only toggles reinstall previously installed packages after the
  container restart (see [Read-Only Mode](read-only-mode.md)).

## See also

- [Monty Routing](routing.md) — the upgrade flow that triggers replay
- [MontySandbox](../execution/monty-sandbox.md) — session recreation on limit change
- [Read-Only Mode](read-only-mode.md) — container restarts that replay history
- [Dual-Backend Architecture](dual-backend.md) — why state matters
