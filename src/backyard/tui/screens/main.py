from __future__ import annotations

import asyncio
from pathlib import Path
from typing import TYPE_CHECKING, cast

# Avoid circular import referece to SandboxApp; defer importing
# until the TUI is loaded.
if TYPE_CHECKING:
    from backyard.tui.app import SandboxApp

from textual.app import ComposeResult
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import Static
from textual.widget import Widget
from backyard.types import FileChanges

from backyard.tui.widgets.cell import Cell
from backyard.tui.widgets.sidebar import SandboxSidebar
from backyard.tui.screens.dialogs import ConfirmDialog, ExportDialog


class MainScreen(Widget):
    @property
    def _typed_app(self) -> SandboxApp:
        from backyard.tui.app import SandboxApp

        return cast(SandboxApp, self.app)

    def compose(self) -> ComposeResult:
        with Horizontal():
            yield SandboxSidebar(id="sidebar")
            with VerticalScroll(id="notebook"):
                yield Cell(cell_number=1)

    def on_mount(self) -> None:
        self._execution_task: asyncio.Task[None] | None = None
        self._last_submitted_code: str = ""
        notebook = self.query_one("#notebook", VerticalScroll)
        notebook.scroll_end(animate=False)

    def on_cell_submitted(self, event: Cell.Submitted) -> None:
        event.stop()
        if self._execution_task is not None and not self._execution_task.done():
            self.app.notify("Already executing a cell", severity="warning")
            return
        self._execute_cell(event.code)

    def on_cell_recall_requested(self, event: Cell.RecallRequested) -> None:
        event.stop()
        if self._last_submitted_code:
            current_cell = self._get_current_cell()
            if current_cell is not None:
                current_cell.set_code(self._last_submitted_code)

    def _get_current_cell(self) -> Cell | None:
        notebook = self.query_one("#notebook", VerticalScroll)
        cells = list(notebook.query(Cell))
        return cells[-1] if cells else None

    def _execute_cell(self, code: str) -> None:
        app = self._typed_app
        sm = app.sandbox_manager
        cell = self._get_current_cell()
        if cell is None:
            return

        self._last_submitted_code = code
        cell.set_loading(True)

        async def run() -> None:
            try:
                execution = await sm.execute_code(code)

                cell.set_loading(False)
                cell.finalize(execution)

                sm_type = sm.active_sandbox_type
                app.active_sandbox_type = sm_type
                app.total_cells = len(sm.history)
                if execution.duration_sec:
                    app.last_duration = execution.duration_sec

                file_changes_text = self._format_file_changes(
                    execution.file_changes, sm.track_file_changes
                )

                sidebar = self.query_one("#sidebar", SandboxSidebar)
                sidebar.update(
                    sandbox_type=sm_type,
                    total_cells=len(sm.history),
                    last_duration=execution.duration_sec or 0.0,
                    max_duration=sm.max_duration_sec or 10.0,
                    max_memory=sm.max_memory_mb or 128,
                    max_cpus=sm.max_cpus or 1.0,
                    workspace=sm.workspace,
                    is_readonly=sm.readonly,
                    file_changes_text=file_changes_text,
                )

                cell_number = (
                    len(list(self.query_one("#notebook", VerticalScroll).query(Cell)))
                    + 1
                )
                new_cell = Cell(cell_number=cell_number)
                notebook = self.query_one("#notebook", VerticalScroll)
                await notebook.mount(new_cell)
                new_cell._code_area.focus()
                notebook.scroll_end(animate=False)

            except Exception as exc:
                cell.set_loading(False)
                cell._output_area.remove_children()
                cell._output_area.display = True
                cell._output_area.mount(
                    Static(
                        f"[bold red]Error:[/bold red] {exc}", classes="execution-error"
                    )
                )

        self._execution_task = asyncio.create_task(run())

    def _format_file_changes(
        self, file_changes: FileChanges | None, tracking_enabled: bool
    ) -> str:
        if not tracking_enabled:
            return "Disabled"
        if file_changes is None:
            return "No changes"
        parts: list[str] = []
        for f in file_changes.added:
            parts.append(f"[green]+ {f}[/green]")
        for f in file_changes.modified:
            parts.append(f"[yellow]~ {f}[/yellow]")
        for f in file_changes.deleted:
            parts.append(f"[red]- {f}[/red]")
        return "\n".join(parts) if parts else "No changes"

    def toggle_sidebar(self) -> None:
        sidebar = self.query_one("#sidebar", SandboxSidebar)
        sidebar.toggle()

    def export_session(self) -> None:
        sm = self._typed_app.sandbox_manager
        if not sm.history:
            self.app.notify("No cells to export", severity="warning")
            return

        def on_export_dialog(path: str | None) -> None:
            if path is None:
                return
            lines: list[str] = []
            for i, execution in enumerate(sm.history, 1):
                inp = execution.inputs
                code = inp.code if inp else ""
                if code:
                    lines.append("# %%")
                    lines.append(code)
                    lines.append("")
            try:
                Path(path).write_text("\n".join(lines))
                self.app.notify(f"Exported to {path}")
            except Exception as exc:
                self.app.notify(f"Export failed: {exc}", severity="error")

        self.app.push_screen(ExportDialog(), on_export_dialog)

    def clear_session(self) -> None:
        def on_confirm(confirmed: bool | None) -> None:
            if confirmed:
                self._do_clear()

        self.app.push_screen(ConfirmDialog("Clear all cells?"), on_confirm)

    def _do_clear(self) -> None:
        self._typed_app.sandbox_manager.clear()
        asyncio.ensure_future(self._do_clear_async())

    async def _do_clear_async(self) -> None:
        notebook = self.query_one("#notebook", VerticalScroll)
        notebook.remove_children()

        cell = Cell(cell_number=1)
        await notebook.mount(cell)
        cell._code_area.focus()

        self._typed_app.total_cells = 0
        self._typed_app.last_duration = 0.0
        self._last_submitted_code = ""

        sidebar = self.query_one("#sidebar", SandboxSidebar)
        sidebar.update(
            total_cells=0,
            last_duration=0.0,
            file_changes_text="Disabled",
        )
