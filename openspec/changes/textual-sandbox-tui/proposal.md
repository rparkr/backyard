## Why

The current TUI at `src/backyard/tui/__main__.py` is a placeholder — it renders a single label and does nothing interactive. Backyard provides a rich dual-backend sandbox (Monty + Container) with fine-grained configuration (CPU, memory, timeout, workspace mounts, read-only mode, etc.), but users must interact with it solely through the Python API. An interactive notebook-style TUI unlocks experimentation, live inspection of sandbox state, visual configuration, and a faster feedback loop for both agents and human developers.

## What Changes

- Replace the placeholder TUI with a **full Textual notebook interface** where users type Python code in cells, execute with `Shift+Enter`, and see rich output rendered inline.
- Add a **sidebar panel** that displays the active sandbox type (Monty vs. Container), current resource limits, workspace mounts, read-only status, file changes from the last cell, and execution stats (total cells, latest timing).
- Add a **settings panel** for all `SandboxConfig` options: CPU, memory, timeout, network toggle, package cache, container image, workspace directories, read-only mode, and upgrade-to-container.
- Implement **async execution** (`Sandbox.run_async`) to keep the UI responsive during code execution.
- Add **session export** — save all cell code as a `.py` file.
- Render cell outputs using Textual widgets: `Tree` for dicts, `DataTable` for dataframes, plain text for stdout/stderr, and error formatting.
- Prevent editing of previous cells while allowing quick access to past code via up-arrow from the current cell.

## Capabilities

### New Capabilities
- `notebook-interface`: Cell-based code input and output with infinite scrollback, Shift+Enter execution, and read-only history.
- `sandbox-sidebar`: Live display of active sandbox type, resource limits, workspace mounts, read-only state, per-cell file changes, and cumulative execution stats.
- `settings-panel`: Interactive configuration UI exposing all `SandboxConfig` parameters with real-time validation.
- `session-export`: Export all executed code cells as a single `.py` file.
- `rich-output-rendering`: Contextual rendering of cell results (Tree for dicts, DataTable for dataframes, formatted errors).

### Modified Capabilities
*(None — this is a new TUI layer on top of the existing sandbox API. No existing spec requirements change.)*

## Impact

- **New dependency**: `textual` (already declared in `pyproject.toml` as an optional `[cli]` extra).
- **Modified file**: `src/backyard/tui/__main__.py` — complete rewrite of the TUI application.
- **New files**: Several new modules under `src/backyard/tui/` (widgets, screens, settings).
- **Sandbox API**: No changes to the existing API. The TUI is a consumer of the public `Sandbox` interface.
- **No breaking changes**: The existing `Sandbox`, `MontySandbox`, and `ContainerSandbox` classes remain unchanged.
