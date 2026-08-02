---
type: Widget Design
title: Settings Panel
description: The modal for configuring resource limits, network, package cache, read-only mode, and workspace.
tags:
  - backyard
  - tui
  - settings
---

# Settings Panel

`SettingsModal` (`tui/screens/settings.py`) is a Textual `ModalScreen` opened with
`Ctrl+S` that configures the live sandbox through `SandboxManager` property setters.
`Escape` or **Cancel** dismisses without changes; **Apply** validates and commits.

## Fields

| Field | Type | Default | Applied to |
|---|---|---|---|
| Timeout (sec) | number `> 0` | 10.0 | `max_duration_sec` |
| Memory (MB) | integer `> 0` | 128 | `max_memory_mb` |
| CPUs | number `> 0` | 1.0 | `max_cpus` |
| Network | switch | off | `enable_network` |
| Package Cache | switch | off | `enable_package_cache` |
| Read-only | switch | on | `readonly` |
| Workspace Paths | comma-separated paths | cwd | `workspace` |

Toggling **Read-only** restarts the container with different mount flags and replays
history — see [Read-Only Mode](../architecture/read-only-mode.md). Enabling **Network**
allows the container to reach the internet (PyPI, etc.) — see
[Security Model](../architecture/security-model.md).

## Validation

Numeric fields are parsed with `float()` / `int()`; a `ValueError` or a non-positive
value marks the form invalid, in which case **Apply** commits nothing and the modal
stays open. `Input(type="number")` also restricts typing. Invalid input does not
partially apply — all-or-nothing semantics.

## Reset to Defaults

Restores the initial values in the form (10.0 s, 128 MB, 1.0 CPU, no network, no cache,
read-only, workspace = cwd) but does not apply them until **Apply** is pressed.

## Design notes

- The modal operates directly on the `SandboxManager` proxy, so the values the user
  sees always match the sandbox's actual configuration (the TUI keeps no duplicate
  settings state).
- After dismissal, the sidebar is refreshed from the manager so displayed limits stay
  truthful.

## See also

- [Application Overview](app-overview.md) — the `Ctrl+S` binding
- [Sidebar](sidebar.md) — where the applied values are shown
- [Sandbox API](../architecture/sandbox-api.md) — the underlying config surface
