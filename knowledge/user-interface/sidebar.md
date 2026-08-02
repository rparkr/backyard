---
type: Widget Design
title: Sidebar
description: The collapsible status panel showing sandbox state and file changes.
tags:
  - backyard
  - tui
  - sidebar
---

# Sidebar

`SandboxSidebar` (`tui/widgets/sidebar.py`) is a collapsible panel on the left of the
main screen showing the sandbox's live state. It is mounted as `#sidebar` and toggled
with `Ctrl+B` (`MainScreen.toggle_sidebar`).

## Content

The sidebar displays:

- **Sandbox type** — `CONTAINER`, `MONTY`, or `AUTO` as reported by
  `SandboxManager.active_sandbox_type`
- **Session stats** — total cells executed and last execution duration
- **Resource limits** — max duration (s), memory (MB), and CPUs
- **Configuration** — workspace paths and whether the sandbox is read-only
- **File changes** — a merged view of added/modified/deleted files across all executed
  cells, color-coded (green `+`, yellow `~`, red `-`)

`SandboxApp` keeps the sidebar fresh via reactive attributes: `watch_active_sandbox_type`,
`watch_total_cells`, and `watch_last_duration` each call `sidebar.update(...)` when their
value changes, and `MainScreen` pushes the full state (including limits and file
changes) after every execution.

## Merged file changes

File changes are not shown per cell; `MainScreen._format_file_changes` collects every
`file_changes` from history and merges them with `FileChanges.merge()` (see
[Filesystem Isolation](../architecture/filesystem-isolation.md)) so the sidebar shows
the cumulative net effect of the session — useful for an agent working on a project.

## Design notes

- The sidebar is a `Widget` (not a screen) so it can sit beside the notebook in the
  `Horizontal` layout and be toggled without layout churn.
- Toggling hides it entirely; Textual's `display` flag keeps the notebook at full
  width when hidden.

## See also

- [Application Overview](app-overview.md) — bindings and reactive updates
- [Notebook Interface](notebook-interface.md) — the layout it lives in
- [Filesystem Isolation](../architecture/filesystem-isolation.md) — where file changes come from
