## Context

The existing `src/backyard/tui/__main__.py` is a 33-line placeholder that renders a single `Label("Backyard Sandbox CLI")`. Textual is already declared as an optional dependency under the `[cli]` extra. The sandbox API (`Sandbox`) provides both sync (`run`) and async (`run_async`) execution, full `SandboxConfig` support, history replay, and read-only mode — all of which the TUI must expose.

The TUI must work headlessly (SSH, no desktop) and be responsive during long-running code execution.

## Goals / Non-Goals

**Goals:**
- Replace the placeholder with a full notebook-style TUI using Textual.
- Support cell-based code input/output with infinite scrollback.
- Display live sandbox state in a sidebar (active type, limits, mounts, stats).
- Provide a settings panel for all `SandboxConfig` parameters.
- Use `Sandbox.run_async()` to keep the UI responsive.
- Enable session export as `.py`.
- Render rich outputs (dicts as trees, dataframes as tables, errors as formatted text).

**Non-Goals:**
- Cell reordering or deletion.
- Multi-user or remote sandbox management.
- Jupyter kernel protocol compatibility.
- Replacing the existing programmatic Python API.
- Support for plotting / image output (RichOutput) in initial version.

## Decisions

### 1. Single-screen layout with modal settings
- **Choice**: Main screen with a collapsible right sidebar + modal overlay for settings.
- **Rationale**: A notebook is a single-focus activity. Screen switching would add friction. Settings are infrequently changed, so a modal is appropriate. The sidebar is always visible (or toggleable) to keep sandbox state transparent.
- **Alternatives considered**: Multi-screen navigation (adds complexity, reduces flow).

### 2. Async execution via `asyncio.create_task`
- **Choice**: Spawn `sandbox.run_async()` as a task, show a loading indicator, render output on completion.
- **Rationale**: Prevents UI freeze during long execution. Textual's event loop runs on `asyncio`, so this is the natural pattern.
- **Alternatives considered**: Thread pool (adds thread-safety concerns), sync `run()` with `run_in_executor` (unnecessary indirection when async API exists).

### 3. Read-only history cells via `TextArea(read_only=True)`
- **Choice**: Previous cells use `TextArea` with `read_only=True` and muted styling. Clicking them highlights but does not enable editing.
- **Rationale**: Keeps code rendering consistent (same widget, different mode). Textual's `TextArea` supports syntax highlighting natively.
- **Alternatives considered**: `Label` / `Static` with formatted code (loses selection and up-arrow capture).

### 4. Cell output as a composite widget
- **Choice**: Each cell has a `Cell` widget containing a `TextArea` (code) and a `Vertical` container (output). Output widgets are swapped based on result type.
- **Rationale**: Allows each cell to independently render its result. Type-based rendering (Tree for dict, DataTable for DataFrame, Static for text) matches user expectations.
- **Alternatives considered**: Single output area that updates (harder to associate with cells).

### 5. Sidebar reactivity via Textual `reactive` attributes
- **Choice**: Sidebar binds to reactive attributes on the `SandboxApp` (e.g., `active_type`, `total_cells`, `last_duration`), which are updated after each execution.
- **Rationale**: Textual's reactive system handles re-rendering automatically. No manual refresh timers needed.
- **Alternatives considered**: Polling, manual refresh button (inferior UX).

### 6. File layout under `src/backyard/tui/`
- **Choice**: Split into focused modules rather than one monolithic file.
- **Rationale**: The TUI has several distinct concerns (layout, cells, sidebar, settings, sandbox lifecycle). Keeping them separate improves maintainability and testability.
- **Layout**:
  - `__main__.py` — Entry point: `app.run()`.
  - `app.py` — `SandboxApp(App)`: theme, keybindings, composition, sandbox management.
  - `screens/main.py` — `MainScreen`: notebook + sidebar layout.
  - `screens/settings.py` — `SettingsModal`: modal form for config.
  - `widgets/cell.py` — `Cell` widget: code TextArea + output container.
  - `widgets/sidebar.py` — `SandboxSidebar`: sandbox state display.
  - `widgets/output.py` — `OutputRenderer`: type-dispatched result widgets.
  - `sandbox_manager.py` — `SandboxManager`: async wrapper managing the `Sandbox` instance.

## Risks / Trade-offs

- **Textual version compatibility**: Textual 8.x is still evolving. Breaking changes between minor versions could require adjustments. → Pin to a known-good version range in `pyproject.toml`.
- **Async execution state**: If a cell is running and the user tries to close the app, the task may be in-flight. → Use `App.action_quit` to cancel pending tasks gracefully.
- **Large output data**: A DataFrame with millions of rows could freeze the UI when populating a `DataTable`. → Limit rendered rows (e.g., first 100) with a truncation notice.
- **Monty async limitation**: `MontySandbox.run_async` does not support directory mounts. → The TUI always calls `Sandbox.run_async()`; the sandbox handles backend selection internally. This is transparent to the TUI.
