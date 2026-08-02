---
type: Overview
title: Application Overview
description: The SandboxApp Textual application: structure, key bindings, and sandbox lifecycle.
tags:
  - backyard
  - tui
  - textual
---

# Application Overview

`SandboxApp` (`tui/app.py`) is a Textual application that provides the notebook
front-end for the [Sandbox](../architecture/sandbox-api.md). It is the `backyard`
entry point (`tui/__main__.py` runs `app.run()`).

## Structure

```mermaid
flowchart TD
    A["SandboxApp"] --> B["SandboxManager"]
    A --> C["MainScreen"]
    C --> D["SandboxSidebar"]
    C --> E["Cell 1…N"]
    B --> F["Sandbox"]
    F --> G["MontySandbox"]
    F --> H["ContainerSandbox"]
```

`SandboxManager` (`tui/sandbox_manager.py`) is a thin wrapper around `Sandbox` that
tracks `is_executing`, proxies settings (resource limits, network, package cache,
workspace, read-only), and exposes `history`. The TUI constructs it with conservative
defaults for a desktop tool:

```python
SandboxManager(readonly=True, workspace=[Path.cwd()])
```

- read-only by default, so cell code cannot modify the project
- the workspace (working directory) is mounted for file-change tracking

## Key bindings

| Key | Action |
|---|---|
| `Ctrl+J` / `Ctrl+Enter` | Execute the current cell |
| `Ctrl+B` | Toggle the sidebar |
| `Ctrl+S` | Open settings |
| `Ctrl+E` | Export the session to a `.py` file |
| `Ctrl+L` | Clear the session (confirmation dialog) |

## Lifecycle

- `on_mount` sets the window title; `on_unmount` calls `sandbox.close()` to release
  the container or Monty session.
- Reactive attributes (`active_sandbox_type`, `total_cells`, `last_duration`) update
  the sidebar whenever they change.
- Execution is serialized: submitting a cell while one is running shows a "Already
  executing a cell" notification instead of queueing.

## Theme

The UI uses a dark, monochrome palette with Nord-inspired accents: stdout is a soft
green, stderr amber, errors red, results near-white. It is intentionally minimal for
long terminal sessions.

## See also

- [Notebook Interface](notebook-interface.md) — what happens when a cell runs
- [Sidebar](sidebar.md) — the status panel
- [Settings Panel](settings-panel.md) — runtime configuration
- [Sandbox API](../architecture/sandbox-api.md) — the underlying unified interface
