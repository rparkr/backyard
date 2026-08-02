---
type: Subsystem Design
title: Read-Only Mode
description: Dynamic read-only permission switching on both backends.
tags:
  - backyard
  - security
  - readonly
---

# Read-Only Mode

Read-only mode lets a caller start a sandbox that cannot modify the filesystem, then
dynamically grant or revoke write access mid-session. This is designed for AI agents
that should be able to *read* a workspace freely but only *write* when explicitly
allowed.

## Public API

- `Sandbox(readonly=True)` — start in read-only mode.
- `grant_write_access()` / `revoke_write_access()` — dynamic switching (async variants
  included).
- `readonly` property — current state.

## Monty behavior

- The `RestrictedOSAccess` layer (see [RestrictedOSAccess](../execution/restricted-os-access.md))
  blocks a fixed set of write operations (`write`, `unlink`, `mkdir`, `rename`,
  `chmod`, `symlink`, ...) with a `PermissionError` when `readonly` is set.
- Toggling is a flag flip — no session recreation, no replay. The flag is read per
  operation inside `dispatch()`.
- Write violations surface as `SandboxPermissionError` via `_wrap_exception()`.

## Container behavior

- Workspace bind mounts use `ro,z` in read-only mode and `rw,z` in read-write mode
  (`z` is the SELinux shared-label flag; see below).
- Toggling restarts the container with the new mount flags, re-installs previously
  installed packages, and **replays history** to restore session state:

```mermaid
flowchart LR
    A["revoke_write_access()"] --> B["restart container with ro,z mounts"]
    B --> C["reinstall packages"]
    C --> D["replay history"]
    D --> E["read-only session restored"]
```

- Write violations inside the container surface as `SandboxPermissionError` when the
  daemon error message matches read-only indicators (see
  [Error Hierarchy](errors.md)).

## SELinux mount flag choice

Lowercase `z` (shared label) is used rather than uppercase `Z` (private label):
uppercase `Z` triggers an expensive recursive SELinux relabeling of every file in the
workspace — roughly a 5-second kernel operation per 20k files — while `z` reuses the
existing `container_file_t` label when present. Workspaces routinely contain 20k+
files (e.g. `.venv`), so `Z` would make every container start slow. Shared labeling is
the correct isolation model for the user's own source code.

## Design notes

- The unified `Sandbox` routes toggles to whichever backend is active; container toggles
  trigger the restart+replay path, Monty toggles do not.
- `max_output_bytes` and other host-side limits are unaffected by read-only mode.
- The tmpfs `/tmp` inside the container is always writable regardless of read-only mode
  (it is ephemeral scratch space).

## See also

- [Security Model](security-model.md) — where read-only fits in the defense layers
- [RestrictedOSAccess](../execution/restricted-os-access.md) — Monty enforcement
- [ContainerSandbox](../execution/container-sandbox.md) — mount flags and restarts
- [History Replay](history-replay.md) — state restoration after restarts
- [Error Hierarchy](errors.md) — `SandboxPermissionError`
