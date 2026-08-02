---
type: Reference
title: Package Management
description: Installing PyPI packages inside the container with uv, the cache volume, and offline mode.
tags:
  - backyard
  - packages
  - uv
  - container
---

# Package Management

Third-party Python packages install inside the container at runtime through `uv pipinstall`, driven by the daemon's `packages` request. No packages ship in the base image.

## The `packages` request

The daemon handles `{"packages": [...], "offline": bool}` by running:

```bash
uv pip install --python /home/sandbox/.venv/bin/python <packages...>
```

with `UV_OFFLINE=1` when `offline` is true. Output is logged and streamed back; the
response contains a `results` list with one entry per package:

```json
{"success": true, "results": [{"package": "numpy", "already_installed": false, "message": "Installed numpy 2.1.0"}]}
```

A package that satisfies the current environment is reported as
`already_installed: true` without reinstalling.

## Host-side flow

- `Sandbox.install_packages(packages, offline=...)` forwards to the container backend
  (there is also an async variant, `install_packages_async`).
- The default `SandboxType.CONTAINER` is used, because only the container has network
  access; Monty has no package concept.
- Offline installs use a cache volume (below) and are meant for air-gapped machines.

## The uv cache volume

To avoid re-downloading wheels on every container recreation, the container mounts a
named volume for uv's cache:

```
backyard-sandbox-uv-cache:/home/sandbox/.cache/uv:z
```

The `:z` suffix applies SELinux labeling so the volume is writable. Host writes to the
container filesystem are otherwise forbidden by default (see
[Filesystem Isolation](../architecture/filesystem-isolation.md)).

## Network and cache guard

`install_packages` refuses to run when:

- the sandbox is offline **and** the uv cache is empty (nothing to install from), or
- the sandbox is offline and a non-`uv` container engine is in use.

This guard prevents silent hangs or unexpected network attempts in air-gapped setups.

## Why `uv`?

`uv pip install` is ~10–100× faster than `pip`, produces reproducible installs from a
lock-free resolver, uses a cross-run cache (the volume), and is a single binary already
in the image for venv creation — one tool for everything, with no Python dependency on
the build side. It also runs unprivileged as the `sandbox` user.

## See also

- [Container Image](image.md) — `UV_*` environment and venv location
- [Daemon Protocol](daemon-protocol.md) — the `packages` request
- [Dependency Detection](../architecture/dependency-detection.md) — suggesting packages from `import` statements
- [Filesystem Isolation](../architecture/filesystem-isolation.md) — the cache volume and mount rules
