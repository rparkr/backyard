---
type: Reference
title: Testing
description: Test layout, the mock strategy, and the commands used for verification.
tags:
  - backyard
  - testing
  - pytest
---

# Testing

The project uses `pytest` with a layered test suite: fast unit tests with mocked
containers, and slower integration tests that require a real Docker/Podman daemon.

## Layout

| Directory | Covers |
|---|---|
| `tests/test_sandbox.py` | Unified `Sandbox` routing |
| `tests/test_sandbox_edge_cases.py` | Execution properties, Monty compat analysis, type checking |
| `tests/test_monty_restricted_os.py` | `RestrictedOSAccess` enforcement |
| `tests/test_container_sandbox_unit.py` | `ContainerSandbox` with mocked engines |
| `tests/test_daemon_edge_cases.py` | Daemon handler edge cases |
| `tests/test_utils_*.py` | Logging, runtime detection, files, dependencies |
| `tests/monty/` | MontySandbox integration (real `pydantic-monty`) |
| `tests/container/` | Real Docker/Podman integration: daemon, relay, full sandbox |
| `tests/tui/` | TUI lifecycle via Textual's `Pilot` API |

## Mock strategy

`tests/conftest.py` provides shared fixtures and mocks. The container engine (docker /
podman) is the main thing mocked: unit tests replace `subprocess`-driven engine calls
so `ContainerSandbox` can be exercised without a daemon. Integration tests in
`tests/container/` skip automatically when no engine is available; their containers and
relay processes are session-scoped fixtures, shared across tests so the persistent
relay (one `docker exec` per test file, not per request) keeps the suite fast.

## Commands

```shell
uv run pytest            # all tests (add --cov for coverage)
uv run pytest tests/monty/
uv run pytest tests/container/
uv run ruff check .
uv run ruff format --check .
uv run ty check src/backyard/
```

Type checking is `ty` (Astral's type checker), matching the project's uv tooling.

## What the tests pin down

- Monty compatibility rules (line length, supported modules, `ClassDef`/`Match`/
  `Delete` rejection) — `test_sandbox_edge_cases.py` asserts the exact conditions
  `_can_run_in_monty` enforces.
- The daemon protocol's wire format (request/response JSON) — `test_daemon.py` drives
  `DaemonHandler` directly.
- The relay's `_exchange` framing — `test_relay.py`.
- Error mapping in both backends, so a new error type must be added in three places
  (see [Maintenance](maintenance.md)).
- Edge cases: timeouts, OOM kills, syntax errors, async execution, read-only mode,
  and workspace mounts.

## CI

`.github/workflows/tests.yml` runs the suite twice on GitHub-hosted Ubuntu runners,
once per container engine:

- **test-docker** — removes Podman from `PATH` (runners ship it) so the library's
  podman-first detection selects the Docker engine, then verifies
  `detect_container_runtime()` returns `"docker"` before running the tests.
- **test-podman** — installs a current Podman release
  (`redhat-actions/podman-install`) and fails if the major version is below 5:
  the runner-bundled Podman 4.9.3 does not set `State.OOMKilled` for exec'd
  processes, which silently broke the memory-limit test.

Both jobs rely on `conftest.py`'s autouse fixture that makes pytest `tmp_path`
directories world-accessible. Containers run as a non-root image user (UID 1000);
on CI the runner user is UID 1001, so without the fixture the container user cannot
traverse or write mounted workspaces (Docker has no UID mapping; Podman's keep-id
mapping is unreliable across versions).

## See also

- [Maintenance](maintenance.md) — the workflows these tests protect
- [Limitations](limitations.md) — what integration tests require
