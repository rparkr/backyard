---
type: Reference
title: Container Image
description: The container image definition: base, uv, non-root user, and environment.
tags:
  - backyard
  - container
  - image
  - dockerfile
---

# Container Image

The container image is defined by `src/backyard/container/Dockerfile` and built on
demand by `ContainerSandbox` (tagged `backyard-sandbox` by default). It is kept
deliberately small: the daemon is stdlib-only (see [SandboxShell](sandbox-shell.md)) and
the base is a slim image.

## The Dockerfile

```dockerfile
FROM python:3.14-slim

# uv for package management
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

# Non-root user for container security
RUN useradd -m sandbox
USER sandbox
WORKDIR /sandbox

# Virtual environment for package isolation
RUN uv venv /home/sandbox/.venv
ENV PATH="/home/sandbox/.venv/bin:/bin:${PATH}"
ENV VIRTUAL_ENV="/home/sandbox/.venv"
ENV UV_CACHE_DIR="/home/sandbox/.cache/uv"
ENV UV_LINK_MODE=copy
ENV UV_COMPILE_BYTECODE=1
ENV TMPDIR=/tmp

# Daemon and relay (the only bundled source files)
COPY daemon.py /sandbox/daemon.py
COPY relay.py /sandbox/relay.py

CMD ["python", "/sandbox/daemon.py", "--socket", "/tmp/sandbox.sock"]
```

## Design decisions

- **`python:3.14-slim`** — matches the host requirement floor (Python >= 3.13) while
  staying small.
- **`uv` from the official image** — `uv` is both the package installer and the venv
  creator; no `pip` is needed.
- **Non-root `sandbox` user** — the container process runs as UID 1000, not root; see
  [Security Model](../architecture/security-model.md).
- **`UV_LINK_MODE=copy`** — copies installed packages into the venv instead of
  hard-linking, which is required for the bind-mounted cache volume to behave on
  host/container filesystem boundaries.
- **`UV_COMPILE_BYTECODE=1`** — pre-compiles installed packages to `.pyc` at install
  time, improving runtime import speed.
- **`TMPDIR=/tmp`** — routes `tempfile` / `uv` / `pip` scratch into the bounded,
  `noexec` tmpfs mounted at runtime (see [Security Model](../architecture/security-model.md)).
- **Only `daemon.py` and `relay.py` are copied** — the daemon is stdlib-only, so no
  third-party packages ship in the image itself; user packages install into the venv at
  runtime via [Package Management](package-management.md).

## Image freshness

The image carries a `backyard.source_sha256` label computed from the `Dockerfile`,
`daemon.py`, and `relay.py` contents. `ContainerSandbox` rebuilds the image whenever
the label differs from the current hash — see [ContainerSandbox](container-sandbox.md).

## See also

- [ContainerSandbox](container-sandbox.md) — image build and lifecycle
- [SandboxShell](sandbox-shell.md) — why the daemon is stdlib-only
- [Package Management](package-management.md) — the venv and cache volume
- [Security Model](../architecture/security-model.md) — hardening rationale
