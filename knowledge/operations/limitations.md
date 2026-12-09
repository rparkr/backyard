---
type: Reference
title: Limitations
description: Known constraints of the Monty and container backends and the environments they need.
tags:
  - backyard
  - limitations
---

# Limitations

Honest boundaries of the sandbox, so users and agents can plan around them.

## Monty backend

- Supports stdlib: `annotationlib`, `asyncio`, `base64`, `binascii`, `bisect`,
  `collections` (`deque`, `Counter`, `defaultdict`, `namedtuple`), `colorsys`,
  `copy`, `csv`, `dataclasses` (incl. native `@dataclass`), `datetime`,
  `decimal`, `fnmatch`, `functools`, `hashlib`, `itertools` (`count`, `repeat`,
  `chain`, `islice`, `pairwise`, `compress`, `cycle`), `json`, `keyword`,
  `math`, `os` (`listdir`, `stat`, `mkdir`, `makedirs`, `remove`/`unlink`,
  `rmdir`, `rename`/`replace`, `fspath` + POSIX constants), `pathlib`,
  `posixpath`, `random`, `re`, `stat`, `statistics`, `sys`, `time`, `tomllib`,
  `typing`, `unicodedata`. Anything else routes to the container.
- Rejects `del` statements, `async with`/`async for`, `yield`, exception
  groups, PEP 695 type aliases, lines longer than 65,535 characters, explicit
  metaclasses, and method decorators (`@classmethod`/`@staticmethod`/`@property`).
  Pattern matching, class definitions and inheritance from sandbox classes,
  class/function decorators, and native `@dataclass` stay in Monty.
- Host dataclass/model instances do not cross implicitly: pass them as
  `ClassInstance`/`ClassType` wrappers (see below), or conversion fails with
  `SandboxConversionError`.
- Cannot write files or touch the real filesystem — `os`/`pathlib` calls are mediated
  by `RestrictedOSAccess` (see [RestrictedOSAccess](../execution/restricted-os-access.md)).
- No third-party packages, no network, no subprocesses.
- The feed-duration clock pauses while suspended on host calls, so a hanging
  external function is not bounded by `max_duration_sec`; bound host functions
  yourself. Captured stdout is capped at 10 MiB per execution.
- Results must be JSON-serializable; arbitrary objects are rejected.

## Container backend

- Requires Docker or Podman (rootless Podman is the primary target) and an internet
  connection for the first image build and package installs.
- Image build is on-demand and cached via the `backyard.source_sha256` label; a slow
  network makes the first execution slow.
- gVisor (`runsc`) is auto-detected and used where available; without it, kernel-level
  isolation depends on the engine's default (see
  [Security Model](../architecture/security-model.md)).
- The relay bridges `docker exec` stdio, so extremely large outputs are truncated
  (`max_output_bytes`, default 10 MiB).
- `install_packages` is unavailable in offline mode until the uv cache volume is
  populated; non-uv engines and empty caches are refused (see
  [Package Management](../execution/package-management.md)).

## Routing

- Automatic Monty→Container conversion is blocked while replay would be unsafe:
  the session has file changes, prior code used `external_functions`, or prior
  code received wrapped host objects (see
  [History Replay](../architecture/history-replay.md)).
- Monty state is replayed on explicit conversion; host-object wrappers and
  host-function side effects do not survive an auto-conversion that is blocked
  for safety.

## Platform notes

- The host must run Python ≥ 3.13 (project floor).
- `--userns=keep-id` is applied for Podman only; Docker volume permission behavior can
  differ in rootless setups.
- On Windows, `docker exec` stdio bridging works through Docker Desktop, but the
  host-side Unix socket conventions of the relay differ from WSL2 defaults.

## See also

- [MontySandbox](../execution/monty-sandbox.md) — the supported subset
- [ContainerSandbox](../execution/container-sandbox.md) — runtime requirements
- [Security Model](../architecture/security-model.md) — what isolation is provided
