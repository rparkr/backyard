---
type: Architecture
title: Security Model
description: Defense-in-depth security for both backends: network, resource, and filesystem isolation.
tags:
  - backyard
  - security
  - isolation
---

# Security Model

The sandbox executes arbitrary Python code from AI agents. That code is treated as
untrusted: it must not access or modify resources outside its scope. Security is
defense-in-depth — several independent layers per backend.

## Defense layers

| Mechanism | Monty | Container |
|---|---|---|
| Network isolation | Not applicable (no network support) | `--network none` by default |
| Memory limit | Session `ResourceLimits.max_memory` | `--memory` cgroup |
| CPU limit | Not supported | `--cpus` cgroup |
| Time limit | In-sandbox `max_feed_duration_secs` (per feed) | host-side read timeout on the relay |
| Filesystem isolation | `RestrictedOSAccess` (virtual tree, ignore patterns) | bind mounts expose only the workspace; host isolated by the container boundary |
| Read-only mode | `RestrictedOSAccess` blocks write ops | `ro,z` bind mounts + container restart |
| Process isolation | Separate Rust subprocess worker | Separate container running as a non-root user |
| gVisor (optional) | N/A | Auto-detected; `--runtime runsc` when available |

## Container hardening

1. **Non-root user.** The image creates `sandbox` (UID 1000) via `useradd -m sandbox`
   and runs as `USER sandbox`. See [Container Image](../execution/image.md).
2. **Podman `--userns=keep-id`.** Rootless podman maps container UIDs to subordinate
   UIDs by default, which would block the non-root `sandbox` user from writing to
   host-owned bind mounts. `--userns=keep-id` maps the container user to the host user's
   UID so file permissions work without running as root. Applied only for podman.
3. **Bounded, non-executable tmpfs.** `/tmp` is a `size=N m,noexec,nosuid` tmpfs
   (default 16 MB), ephemeral on exit. `TMPDIR=/tmp` points `tempfile`, `uv`, and `pip`
   at it, so scratch files never hit the container's writable layer.
4. **gVisor (runsc).** Detected automatically by querying the engine's runtime registry
   (`podman info --format {{json .Host.OCIRuntimes}}` or the docker equivalent) rather
   than checking PATH, since the engine must register `runsc` explicitly. When present,
   `--runtime runsc` is added, giving kernel-level isolation. Falls back to the default
   runtime silently if unavailable.
5. **Ignored directories stay visible.** `.git`, `.venv`, `node_modules`,
   `__pycache__`, `.pytest_cache`, `.mypy_cache`, `.ruff_cache` remain visible inside
   the container through the bind mount (so the user can inspect them) but are not on
   `sys.path`, so Python imports are unaffected. An earlier `--tmpfs` shadowing approach
   was removed because podman copies source files into tmpfs memory, causing excessive
   RAM usage.

## Monty hardening

1. **Separate process.** Execution happens in a Rust interpreter subprocess
   (subprocess pool), so a crash in sandboxed code cannot take down the host process.
2. **`RestrictedOSAccess`.** Extends `pydantic_monty.OSAccess` to intercept all
   filesystem operations: write blocking in read-only mode and gitignore-pattern path
   hiding. See [RestrictedOSAccess](../execution/restricted-os-access.md).
3. **Workspace-only root.** The sandbox root is `/sandbox` (or `/sandbox/<first
   workspace dir>`); mounted host directories are the only host paths reachable.

## Boundary notes

- The security boundary for the container is the container itself — the daemon adds no
  further restrictions (it is trusted code inside the sandbox).
- gVisor adds overhead vs. the native runtime; it is used only when detected, never
  forced.
- Monty's `RestrictedOSAccess` cannot prevent all information disclosure (e.g. timing
  attacks); the Rust interpreter is fast but not a formal isolation boundary.
- External functions run **on the host** in Monty mode (see
  [MontySandbox](../execution/monty-sandbox.md)) — they are trusted code by design.

## See also

- [Read-Only Mode](read-only-mode.md) — dynamic write-permission enforcement
- [Filesystem Isolation](filesystem-isolation.md) — mount and ignore mechanics
- [ContainerSandbox](../execution/container-sandbox.md) — run flags in detail
- [Container Image](../execution/image.md) — image-level hardening
- [Limitations](../operations/limitations.md) — what is not protected
