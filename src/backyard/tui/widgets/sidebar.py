from __future__ import annotations

from pathlib import Path

from textual.reactive import reactive
from textual.containers import Vertical
from textual.widgets import Static
from textual.widget import Widget

from backyard.types import SandboxType


class SandboxSidebar(Widget):
    DEFAULT_CSS = """
    SandboxSidebar {
        width: 30;
        height: 100%;
        background: #000000;
        border-right: solid #333333;
        overflow-y: auto;
    }
    SandboxSidebar.-collapsed {
        width: 3;
    }
    SandboxSidebar.-collapsed > * {
        display: none;
    }
    SandboxSidebar .section-title {
        text-style: bold;
        padding: 0 1;
        background: #1b2b42;
        color: #ffffff;
        margin-top: 1;
        margin-bottom: 1;
    }
    SandboxSidebar .section-content {
        padding: 0 1;
        height: auto;
        color: $text;
    }
    SandboxSidebar #type-badge {
        padding: 0 1;
        margin: 0 1 1 1;
        text-style: bold;
    }
    SandboxSidebar .badge-monty {
        background: green 30%;
        color: $text;
    }
    SandboxSidebar .badge-container {
        background: blue 30%;
        color: $text;
    }
    SandboxSidebar .badge-readonly {
        background: orange 30%;
        color: $text;
    }
    SandboxSidebar .badge-readwrite {
        background: green 30%;
        color: $text;
    }
    """

    collapsed = reactive(False)

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._sandbox_type: SandboxType | None = None
        self._total_cells: int = 0
        self._last_duration: float = 0.0
        self._max_duration: float = 10.0
        self._max_memory: int = 128
        self._max_cpus: float = 1.0
        self._workspace: list[Path] = []
        self._is_readonly: bool = False
        self._file_changes_text: str = "Disabled"

    def compose(self):
        with Vertical(id="sidebar-content"):
            yield Static("Status", classes="section-title")
            yield Static("", id="type-badge")
            yield Static("", id="readonly-badge")
            yield Static("Resources", classes="section-title")
            yield Static("", id="resources-content", classes="section-content")
            yield Static("Workspace", classes="section-title")
            yield Static("", id="workspace-content", classes="section-content")
            yield Static("File Changes", classes="section-title")
            yield Static("", id="file-changes-content", classes="section-content")
            yield Static("Stats", classes="section-title")
            yield Static("", id="stats-content", classes="section-content")

    def on_mount(self) -> None:
        self._refresh_all()

    def watch_collapsed(self, collapsed: bool) -> None:
        if collapsed:
            self.add_class("-collapsed")
        else:
            self.remove_class("-collapsed")

    def toggle(self) -> None:
        self.collapsed = not self.collapsed

    def update(
        self,
        sandbox_type: SandboxType | None = None,
        total_cells: int | None = None,
        last_duration: float | None = None,
        max_duration: float | None = None,
        max_memory: int | None = None,
        max_cpus: float | None = None,
        workspace: list[Path] | None = None,
        is_readonly: bool | None = None,
        file_changes_text: str | None = None,
    ) -> None:
        if sandbox_type is not None:
            self._sandbox_type = sandbox_type
        if total_cells is not None:
            self._total_cells = total_cells
        if last_duration is not None:
            self._last_duration = last_duration
        if max_duration is not None:
            self._max_duration = max_duration
        if max_memory is not None:
            self._max_memory = max_memory
        if max_cpus is not None:
            self._max_cpus = max_cpus
        if workspace is not None:
            self._workspace = workspace
        if is_readonly is not None:
            self._is_readonly = is_readonly
        if file_changes_text is not None:
            self._file_changes_text = file_changes_text
        self._refresh_all()

    def _refresh_all(self) -> None:
        self._update_type_badge()
        self._update_readonly_badge()
        self._update_resources()
        self._update_workspace()
        self._update_file_changes()
        self._update_stats()

    def _update_type_badge(self) -> None:
        try:
            badge = self.query_one("#type-badge", Static)
            if (
                self._sandbox_type == SandboxType.CONTAINER
                or str(self._sandbox_type or "") == "container"
            ):
                badge.update(" [b]● Container[/]")
                badge.remove_class("badge-monty")
                badge.add_class("badge-container")
            else:
                badge.update(" [b]● Monty[/]")
                badge.remove_class("badge-container")
                badge.add_class("badge-monty")
        except Exception:
            pass

    def _update_readonly_badge(self) -> None:
        try:
            badge = self.query_one("#readonly-badge", Static)
            if self._is_readonly:
                badge.update(" [b]■ Read Only[/]")
                badge.remove_class("badge-readwrite")
                badge.add_class("badge-readonly")
            else:
                badge.update(" [b]■ Read/Write[/]")
                badge.remove_class("badge-readonly")
                badge.add_class("badge-readwrite")
        except Exception:
            pass

    def _update_resources(self) -> None:
        try:
            content = self.query_one("#resources-content", Static)
            content.update(
                f"Duration: [bold]{self._max_duration}s[/]\n"
                f"Memory: [bold]{self._max_memory} MB[/]\n"
                f"CPUs: [bold]{self._max_cpus}[/]"
            )
        except Exception:
            pass

    def _update_workspace(self) -> None:
        try:
            content = self.query_one("#workspace-content", Static)
            if not self._workspace:
                content.update("[dim]None[/dim]")
            else:
                lines = "\n".join(
                    f"• {p.name if hasattr(p, 'name') else p}" for p in self._workspace
                )
                content.update(lines)
        except Exception:
            pass

    def _update_file_changes(self) -> None:
        try:
            content = self.query_one("#file-changes-content", Static)
            content.update(self._file_changes_text)
        except Exception:
            pass

    def _update_stats(self) -> None:
        try:
            content = self.query_one("#stats-content", Static)
            content.update(
                f"Cells: [bold]{self._total_cells}[/]\n"
                f"Last: [bold]{self._last_duration:.3f}s[/]"
            )
        except Exception:
            pass
