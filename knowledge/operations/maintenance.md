---
type: Reference
title: Maintenance
description: The documented workflows for extending the sandbox — errors, config, daemon requests, and the module mapping.
tags:
  - backyard
  - maintenance
---

# Maintenance

The extension points of the project follow repeatable workflows, so nothing falls
through the cracks when a new error, option, or protocol message is added.

## Adding a new error type

1. Add the class in `errors.py`, inheriting from `SandboxError`.
2. Map it in `monty_sandbox.py:_wrap_exception()`.
3. Map it in `container_sandbox.py:run_async()` (daemon error response).

## Adding a new config option

1. Add the field to `SandboxConfig` in `types.py`.
2. Add the parameter to `Sandbox.__init__()` and both config dicts.
3. Thread it through both backend inits (`MontySandbox`, `ContainerSandbox`).
4. Add a property with getter/setter on `Sandbox` (this is how the TUI's
   `SandboxManager` proxies it).

## Adding a new daemon request type

1. Add the handler branch in `container/daemon.py:DaemonHandler.handle()`.
2. Add the `_handle_*` method.
3. Add a test in `tests/container/test_daemon.py` pinning the wire format.

## Refreshing the module mapping

`utils/module_mapping.json` maps module names to PyPI package names and is sourced from
Marimo. `utils/fetch_mapping.py` downloads the upstream source, extracts the returned
dictionary with `ast` (the downloaded code is never executed), and rewrites the JSON
file. Refresh it manually when new popular packages appear, then re-run the dependency
tests:

```shell
uv run python -m backyard.utils.fetch_mapping
```

The mapping is optional: it only translates import names to differently-named PyPI
packages, and sandboxes fall back to the import name when it is missing or stale. Loading
cached data never blocks execution. Automatic refresh of stale data is opt-in via
`BACKYARD_REFRESH_MODULE_MAPPING=1`; when enabled it runs in a background thread so it
can never block code execution.

## Config environment variables

All `BACKYARD_*` environment variables are read through `utils/config.py` helpers
(`get_bool_env`, `get_int_env`, etc.). New environment-tunable knobs go through these
helpers so they are typed and documented in one place.

## Working with the knowledge bundle

When behavior changes, update the corresponding concept(s) and append to `log.md`
(newest date group first). Rules for edits live in
[The Knowledge Maintenance Contract](../knowledge-contract.md) at the bundle root.

## See also

- [Testing](testing.md) — verification for every workflow above
- [Errors](../architecture/errors.md) — the hierarchy being extended
- [Daemon Protocol](../execution/daemon-protocol.md) — the wire format
