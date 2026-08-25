---
type: Subsystem Design
title: MontySandbox
description: The lightweight Rust-interpreter backend: subprocess pool, session lifecycle, and per-execution timeouts.
tags:
  - backyard
  - monty
  - pydantic-monty
---

# MontySandbox

`MontySandbox` executes Python in a `pydantic-monty` (Rust) interpreter isolated in a
subprocess worker pool. It is the default backend for the unified `Sandbox` because it
is near-instant (cold start ~10 ms) and needs no container runtime.

## Architecture: pool and sessions

`pydantic-monty` v0.0.19+ replaced the in-process `MontyRepl` with a **subprocess worker
pool** and session-based API. As of `v0.0.20`, the pool is async end-to-end on
`tokio` (`PR #639`) and the session dump format was unified into a single
`Dump` type (`PR #692`); `v0.0.21` split the PyPI distribution into
`pydantic-monty` (metapackage) + `pydantic-monty-client`/`runtime` (`PR #678`)
and versions the wire protocol independently (`PR #693`). The `backyard` code
still uses the `AsyncMonty`/`AsyncMontySession` `feed_run` path, which remains
compatible (`checkout` gains optional `type_check_format`/`type_check_color`
but defaults keep the old call shape).

- **`AsyncMonty` pool** — spawns Rust subprocess workers; created once per
  `MontySandbox` instance. `request_timeout` is set at construction and immutable.
- **`MontySession` / `AsyncMontySession`** — checked out of the pool on first execution
  and reused across calls. Preserves state (variables, imports) across `feed_run()` calls.

```python
self._pool = AsyncMonty(request_timeout=..., min_processes=1)
# lazy: pool.__aenter__() on first use; session = pool.checkout(limits=...).__aenter__()
```

The pool stays alive across `clear()` (which only closes the session); `close()`
shuts both down. Workers are cheap (~10 ms cold start) so a dedicated pool per sandbox
instance beats any global sharing scheme.

## Session lifecycle and resource limits

Resource limits are set at **checkout time** and immutable for the session's lifetime.
When `max_memory_mb` or `max_recursion_depth` changes, `MontySandbox`:

1. Dumps/closes the current session.
2. Checks out a new session from the pool with the new limits.
3. The unified `Sandbox` replays history on the fresh session (see
   [History Replay](../architecture/history-replay.md)).

`load_session()` is *not* used for limit changes — it restores the dump's original
limits. `type_check` / `type_check_stubs` / `dataclass_registry` changes also recreate
the session.

## Timeouts: per-execution via `request_timeout`

v0.0.19 exposes two independent timeout mechanisms:

| Mechanism | Scope | Set where | Error type |
|---|---|---|---|
| `request_timeout` | Per protocol turn (effectively per feed) | pool construction | `MontyCrashedError(timed_out=True)` |
| `max_duration_secs` (limits) | Cumulative across all feeds in the session | `pool.checkout(limits=...)` | `MontyRuntimeError("TimeoutError...")` |

**Decision: rely solely on `request_timeout`; never set `max_duration_secs` in the
limits dict.** Rationale:

1. Backyard needs per-execution timeouts to match the container backend
   (`asyncio.wait_for` on the relay read).
2. Cumulative budgets are a footgun with replay: replaying past blocks against a fresh
   session would consume the budget, starving the next block (a 10 s budget with 9 s of
   history leaves 1 s for the next call).
3. Omitting `max_duration_secs` means no cumulative metering at all — confirmed safe in
   upstream source (`duration_budget` becomes `None`, in-sandbox time checks no-op).
4. `request_timeout` is effectively per-feed: a feed is one protocol turn for typical
   code; OS-heavy code segments into multiple turns, each bounded.

Consequently, `MontySandbox.run(max_duration_sec=...)` accepts the parameter for API
consistency but does not override the pool-level timeout. Changing
`Sandbox.max_duration_sec` recreates the pool with the new `request_timeout` and replays
history.

## Execution features

- **`feed_run(code, inputs=..., external_lookup=..., print_callback=..., mount=...,
  os=...)`** — the single execution path for both sync and async callers (async version
  is `await session.feed_run(...)`, which correctly supports mounts).
- **External functions** — host-side callables injected via `external_lookup`; they run
  outside the sandbox. Coroutine functions or async syntax in the code trigger async
  mode (`_requires_async`).
- **Inputs** — named kwargs (`sb.run("x * 2", x=21)`) are injected into the session
  namespace as `inputs`.
- **Type checking** — optional `type_check` with `type_check_stubs` and a
  `dataclass_registry` for the Monty type checker.
- **Print capture** — `print_callback` accumulates stdout lines into the
  `SandboxExecution` instead of relying on process pipes.
- **Memory files** — input files are read into `MemoryFile`s; created/modified
  `MemoryFile`s are returned as `execution.files`.

## Supported Python subset

See [Monty Routing](../architecture/routing.md) for the compatibility rules. As of
`pydantic-monty` `v0.0.21`, Monty supports stdlib `asyncio`, `collections`
(`deque`, `Counter`, `defaultdict`, `namedtuple`), `dataclasses` (including
native `@dataclass` defined inside the sandbox), `datetime`, `itertools`
(`count`, `repeat`, `chain`, `islice`, `pairwise`, `compress`, `cycle`),
`json`, `math`, `os` (`listdir`, `stat`, `mkdir`, etc. + POSIX constants),
`pathlib`, `re`, `sys`, `typing`; plus classes, class/function decorators
(but not class inheritance/metaclasses or method decorators), `match` and
`del` remain unsupported. No third-party package installation.

## Python 3.13 monkey-patch

`pydantic-monty`'s `OSAccess._get_entry` crashes on empty path parts under Python 3.13
(`*dir_parts, name = PurePosixPath(path).parts`). `monty_sandbox.py` applies a
monkey-patch returning the tree root when `parts` is empty. Verified still needed
on `v0.0.21`; mount confinement in `v0.0.20` now uses `cap-std` descriptors
(`PR #669`) but did not fix this edge case. A TODO marks it for removal once
upstream fixes the issue.

## Error mapping

Upstream exceptions are wrapped into the `SandboxError` hierarchy by
`_wrap_exception()` — see [Error Hierarchy](../architecture/errors.md) for the full
table. Key points: worker timeouts arrive as `MontyCrashedError(timed_out=True)`,
worker crashes as `MontyCrashedError(timed_out=False)`, and `MontyConversionError` maps
to `SandboxRuntimeError`. The session is lost when a worker crashes or times out; the
next `run()` checks out a fresh session automatically.

## See also

- [RestrictedOSAccess](restricted-os-access.md) — the filesystem layer used by `feed_run`
- [Monty Routing](../architecture/routing.md) — compatibility detection
- [Error Hierarchy](../architecture/errors.md) — exception mapping
- [History Replay](../architecture/history-replay.md) — state restoration on limit changes
- [Limitations](../operations/limitations.md) — Monty feature boundaries
