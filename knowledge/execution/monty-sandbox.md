---
type: Subsystem Design
title: MontySandbox
description: The lightweight Rust-interpreter backend: subprocess pool, session lifecycle, mounts, working directory, and per-feed timeouts.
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

`pydantic-monty` 1.7.0 provides a **subprocess worker pool** and session-based API.
The PyPI distribution is split into `pydantic-monty` (metapackage) plus
`pydantic-monty-client`/`pydantic-monty-runtime`, with a versioned wire protocol.
Backyard uses the async `AsyncMonty`/`AsyncMontySession` `feed_run` path.

- **`AsyncMonty` pool** — spawns Rust subprocess workers; created once per
  `MontySandbox` instance. No pool-level `request_timeout` is set: feed-level
  limits are enforced inside the sandbox (see Timeouts).
- **`AsyncMontySession`** — checked out of the pool on first execution and reused
  across calls. The session is the unit of state, limits, mounts, working
  directory, and host-object identity; a `run()` is one feed inside it.
- **`MountDir`** — opens a host directory at construction and holds its handle
  until `close()`. Backyard builds one set of mounts, reuses it across feeds,
  and rebuilds it only when the read-only mode changes (`mode` is fixed at
  construction).

```python
self._pool = AsyncMonty(min_processes=1)
# lazy: pool.__aenter__() on first use; session = pool.checkout(limits=...).__aenter__()
# mounts = [MountDir(host_path=..., virtual_path='/sandbox/<name>', mode=...)]
```

The pool stays alive across `clear()` (which only closes the session); `close()`
shuts both down and releases mounts. Workers are cheap (~10 ms cold start) so a
dedicated pool per sandbox instance beats any global sharing scheme: each
sandbox's lifecycle (sync/async, event loop, close) stays self-contained.

## Session lifecycle and resource limits

Resource limits are set at **checkout time** and fixed for that session. When
`max_duration_sec`, `max_memory_mb`, or `max_recursion_depth` changes,
`MontySandbox`:

1. Dumps the current session to opaque bytes.
2. Closes it and checks out a new session with the new limits.
3. Restores the dump with `load_session()`, so globals and definitions survive
   without re-executing code or repeating host side effects.

The unified `Sandbox` additionally clears and replays its replay log on its own
limit setters (preserving the `progress_callback` contract); both paths end in
a session with the new limits and the old state. `type_check` /
`type_check_stubs` changes start a fresh session in `MontySandbox`, because the
type checker's accumulated context is not part of the dump.

After a feed hits a time or memory limit, the session is closed rather than
reused: a limit stops execution mid-operation and leaves no guarantees about
the sandbox heap. A worker crash (`MontyCrashedError`) likewise discards it.

## Working directory and mounts

The first feed of a session passes an explicit `cwd=` to `feed_run`: the first
workspace mount's virtual path (`/sandbox/<name>`), matching the container
backend's `--workdir`; `"/sandbox"` when only in-memory input files exist; or
`"/"` otherwise. The working directory then persists across feeds, including
any `os.chdir()` in sandboxed code, as REPL semantics require.

Workspace directories are `MountDir`s at `/sandbox/<dir_name>`. In-memory input
files are `MemoryFile`s under `/sandbox/` via `RestrictedOSAccess` with
`root_dir="/sandbox"` — the same layout the container uses. `root_dir` only
normalizes relative memory-file paths at construction; it is not the working
directory, and it must never point inside a mount (which shadows input files).
With a workspace mounted, relative paths resolve inside it and input files are
addressed absolutely (`/sandbox/<file>`), exactly as in the container.

## Timeouts: per-feed via `max_feed_duration_secs`

Monty enforces execution time inside the sandbox through `ResourceLimits`, not
by killing the worker:

| Mechanism | Scope | Set where | Error type |
|---|---|---|---|
| `max_feed_duration_secs` | One `feed_run` | `pool.checkout(limits=...)` | `MontyRuntimeError` wrapping `TimeoutError` |
| `max_turn_duration_secs` | Time between host round trips | `pool.checkout(limits=...)` | `MontyRuntimeError` wrapping `TimeoutError` |
| `request_timeout` | Client-side protocol turn; kills the worker | pool construction | `MontyCrashedError(timed_out=True)` |

**Decision: rely on `max_feed_duration_secs`; do not set `request_timeout`.**
The sandbox raises a catchable `TimeoutError`, mapped to `SandboxTimeoutError`
with a rendered traceback, and the worker survives. The budget restarts on
every feed — it is not cumulative — so replaying history cannot starve later
calls. Per-call `max_duration_sec` overrides apply through the dump/checkout/
load cycle described above. Because a timeout can leave the sandbox heap in an
unspecified state, the session is discarded after a timeout.

## Execution features

- **`feed_run(code, inputs=..., external_lookup=..., print_callback=..., mount=...,
  cwd=..., os=...)`** — the single execution path for both sync and async callers.
- **External functions** — host-side callables injected via `external_lookup`; they run
  outside the sandbox. Coroutine functions or async syntax in the code trigger async
  mode (`_requires_async`).
- **Inputs** — named kwargs (`sb.run("x * 2", x=21)`) are injected into the session
  namespace as `inputs`. Host objects (dataclasses, models) cross only when
  wrapped explicitly in `ClassInstance`/`ClassType` (re-exported by `backyard`);
  plain instances raise `SandboxConversionError`. See the data-contract section
  in the usage guide for the alternatives (explicit wrappers, recursive
  `convert_value` wrappers for nesting, or deliberate dict coercion).
- **Type checking** — optional `type_check` with `type_check_stubs` for the
  Monty type checker; failures map to `SandboxTypeCheckError`.
- **Print capture** — `print_callback` accumulates stdout lines into the
  `SandboxExecution` instead of relying on process pipes.
- **Memory files** — input files are read into `MemoryFile`s; created/modified
  `MemoryFile`s are returned as `execution.files`.

## Supported Python subset

See [Monty Routing](../architecture/routing.md) for the compatibility rules. As of
`pydantic-monty` `1.7.0`, Monty supports the module set listed there plus classes,
class inheritance from sandbox classes, pattern matching, class/function
decorators, and native `@dataclass`. Explicit metaclasses, method decorators,
`del`, `async with`/`async for`, `yield`, exception groups, and PEP 695 type
aliases remain unsupported and route to the container. No third-party package
installation.

## Empty-path handling on Python 3.13

Upstream `OSAccess._get_entry` unpacks `PurePosixPath(path).parts`, which is
empty for `''` and `'.'`, raising `ValueError`. `RestrictedOSAccess` overrides
`_get_entry` (with the 1.7 `strict` keyword) to return the root directory for
empty paths instead of patching upstream globally.

## Error mapping

Upstream exceptions are wrapped into the `SandboxError` hierarchy by
`_wrap_exception()` — see [Error Hierarchy](../architecture/errors.md) for the full
table. Classification uses `MontyError.exception()` typed inner exceptions.
`MontySyntaxError` maps to `SandboxSyntaxError`, `MontyTypingError` to
`SandboxTypeCheckError`, and `MontyConversionError` to
`SandboxConversionError`. The session is discarded after a time/memory limit
or a worker crash; the next `run()` checks out a fresh session automatically.

## See also

- [RestrictedOSAccess](restricted-os-access.md) — the filesystem layer used by `feed_run`
- [Monty Routing](../architecture/routing.md) — compatibility detection
- [Error Hierarchy](../architecture/errors.md) — exception mapping
- [History Replay](../architecture/history-replay.md) — state restoration on limit changes
- [Limitations](../operations/limitations.md) — Monty feature boundaries
