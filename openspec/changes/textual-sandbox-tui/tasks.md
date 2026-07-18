## 1. Project Setup

- [x] 1.1 Create directory structure: `screens/`, `widgets/` under `src/backyard/tui/` (renamed from `cli/`)
- [x] 1.2 Create `__init__.py` files for the new sub-packages
- [x] 1.3 Update `__main__.py` to import and run `SandboxApp` from `app.py`

## 2. Application Shell

- [x] 2.1 Create `app.py` with `SandboxApp(App)` class: theme, CSS, keybindings (Ctrl+B sidebar, Ctrl+S settings, Ctrl+E export, Ctrl+L clear)
- [x] 2.2 Create `screens/main.py` with `MainScreen` layout: collapsible sidebar on the right, notebook area filling the rest
- [x] 2.3 Wire app entry point in `__main__.py` to instantiate `Sandbox` and pass it to `SandboxApp` (via `SandboxManager`)

## 3. Cell Widget

- [x] 3.1 Create `widgets/cell.py` with `Cell` widget: `TextArea` for code input with Python syntax highlighting
- [x] 3.2 Add output container below the code area (a `Vertical` that gets populated after execution)
- [x] 3.3 Support read-only mode (set `TextArea.read_only=True`, apply muted styling)
- [x] 3.4 Add loading indicator widget shown during execution
- [x] 3.5 Update reactive values: cell number label, read-only state

## 4. Notebook Area

- [x] 4.1 Create `NotebookArea` widget (or compose within `MainScreen`): a `VerticalScroll` containing the list of `Cell` widgets
- [x] 4.2 Manage cell lifecycle: add new cell after execution, auto-scroll to latest cell
- [x] 4.3 Prevent execution while another cell is running (ignore Shift+Enter, show notification)
- [x] 4.4 Implement up-arrow code recall: when current cell is empty and up arrow is pressed, copy last cell's code into current cell
- [x] 4.5 Wire Shift+Enter keybinding to execute the current cell's code

## 5. Async Execution

- [x] 5.1 Create `SandboxManager` wrapper: holds `Sandbox`, provides `execute_code()` async method
- [x] 5.2 Implement execution flow: call `Sandbox.run_async()`, capture `SandboxExecution` result
- [x] 5.3 On execution start: show loading indicator on the current cell
- [x] 5.4 On execution complete: finalize current cell (read-only, render output), append new editable cell
- [x] 5.5 On execution failure: render error output or exception traceback
- [x] 5.6 Handle graceful shutdown: cancel in-flight execution task when app exits

## 6. Sandbox Sidebar

- [x] 6.1 Create `widgets/sidebar.py` with `SandboxSidebar` widget: vertical layout with labeled sections
- [x] 6.2 Add sandbox type badge (Monty green / Container blue) using `Sandbox.active_sandbox_type`
- [x] 6.3 Add resource limits display: `max_duration_sec`, `max_memory_mb`, `max_cpus`
- [x] 6.4 Add workspace mount list (or "None" if empty)
- [x] 6.5 Add read-only status indicator
- [x] 6.6 Add file changes section showing latest cell's `file_changes` (or "Disabled" if tracking off)
- [x] 6.7 Add execution stats: total cells count, latest execution duration
- [x] 6.8 Implement collapsibility: Ctrl+B toggle, collapsed → thin bar, expanded → full sidebar

## 7. Settings Modal

- [x] 7.1 Create `screens/settings.py` with `SettingsModal(ModalScreen)`: form layout with labeled inputs
- [x] 7.2 Add number input for `max_duration_sec` with validation (positive number)
- [x] 7.3 Add number input for `max_memory_mb` with validation (positive integer)
- [x] 7.4 Add number input for `max_cpus` with validation (positive number)
- [x] 7.5 Add toggle switches for `enable_network` and `enable_package_cache`
- [x] 7.6 Add text input for `image_name`
- [x] 7.7 Add multiline input for workspace paths (comma/newline separated)
- [x] 7.8 Add "Apply", "Cancel", and "Reset to Defaults" buttons
- [x] 7.9 Wire Apply to call Sandbox setters; Cancel to discard; Reset to restore defaults
- [x] 7.10 Wire Ctrl+S keybinding to open the modal, Escape to close

## 8. Rich Output Rendering

- [x] 8.1 Create `widgets/output.py` with `render_output()`: dispatches to type-specific renderers based on `SandboxExecution.result`
- [x] 8.2 Implement plain text renderer (str, int, float, bool, None): `Static` widget with formatted text
- [x] 8.3 Implement stdout/stderr display: `Static` widgets, stderr in yellow/red
- [x] 8.4 Implement dict renderer: Textual `Tree` widget with recursive nesting
- [x] 8.5 Implement list renderer: numbered list or single-column `DataTable`
- [x] 8.6 Implement DataFrame renderer: `DataTable` with column headers, truncate at 100 rows
- [x] 8.7 Implement error renderer: error type + message with red styling
- [x] 8.8 Wire into `Cell.finalize()` so output is rendered after each execution completes

## 9. Session Export

- [x] 9.1 Implement export action: collect code from all executed cells
- [x] 9.2 Create export dialog (`ExportDialog` in `screens/dialogs.py`)
- [x] 9.3 Write `.py` file with cell separators (`# --- Cell N ---`)
- [x] 9.4 Wire Ctrl+E keybinding to trigger export
- [x] 9.5 Show confirmation notification on success, error notification on failure

## 10. Clear Session

- [x] 10.1 Implement clear action: confirmation dialog (`ConfirmDialog`), then remove all cells and call `Sandbox.clear()`
- [x] 10.2 Wire clear keybinding (Ctrl+L)
- [x] 10.3 After clear: show a single empty editable cell

## 11. Polish and Testing

- [x] 11.1 Add CSS styling: colors, spacing, cell borders, sidebar styling
- [ ] 11.2 Test async execution with valid code, invalid code, long-running code
- [ ] 11.3 Test sidebar reactivity: values update after execution and settings changes
- [ ] 11.4 Test settings modal: valid/invalid input, apply, cancel, reset
- [ ] 11.5 Test export: with cells, without cells, custom path
- [ ] 11.6 Test clear: confirm and cancel paths
- [ ] 11.7 Test up-arrow recall, read-only cell behavior, scroll behavior
- [ ] 11.8 Verify `sandbox` CLI entry point works: `uv run sandbox`
