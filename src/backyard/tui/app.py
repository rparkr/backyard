from __future__ import annotations

from pathlib import Path

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.reactive import reactive
from textual.widgets import Header, Footer

from backyard.types import SandboxType

from backyard.tui.sandbox_manager import SandboxManager
from backyard.tui.screens.main import MainScreen
from backyard.tui.screens.settings import SettingsModal


class SandboxApp(App):
    CSS = """
    Screen {
        background: #000000;
    }
    #notebook {
        width: 1fr;
        height: 100%;
        overflow-y: auto;
        background: #000000;
    }
    .stdout {
        color: #a3be8c;
    }
    .stderr {
        color: #ebcb8b;
    }
    .execution-error {
        color: #bf616a;
        background: #bf616a 10%;
        padding: 0 1;
        margin: 1 0;
    }
    .result-text {
        color: #eceff4;
        padding: 0 1;
    }
    .result-json {
        margin: 1 0;
    }
    .result-table {
        margin: 1 0;
    }
    .file-changes {
        color: #eceff4;
        margin-top: 1;
        padding: 0 1;
        border-top: dashed #333333;
    }
    #dialog, #clear-dialog {
        align: center middle;
        width: 40;
        height: auto;
        padding: 1 2;
        background: #0d1117;
        border: thick $primary;
    }
    #dialog Button, #clear-dialog Button {
        margin: 0 1 0 0;
    }
    #export-input {
        margin: 0 0 1 0;
    }
    """

    BINDINGS = [
        Binding("ctrl+b", "toggle_sidebar", "Sidebar", show=True, priority=True),
        Binding("ctrl+s", "open_settings", "Settings", show=True, priority=True),
        Binding("ctrl+e", "export_session", "Export", show=True, priority=True),
        Binding("ctrl+l", "clear_session", "Clear", show=True, priority=True),
    ]

    active_sandbox_type: reactive[SandboxType | None] = reactive(None)
    total_cells: reactive[int] = reactive(0)
    last_duration: reactive[float] = reactive(0.0)

    def __init__(self) -> None:
        super().__init__()
        self.sandbox_manager = SandboxManager(readonly=True, workspace=[Path.cwd()])

    def on_unmount(self) -> None:
        self.sandbox_manager.sandbox.close()

    def compose(self) -> ComposeResult:
        yield Header(show_clock=False)
        yield MainScreen()
        yield Footer()

    def on_mount(self) -> None:
        self.title = "Backyard Sandbox"
        self.sub_title = "Interactive Python Sandbox"

    def action_toggle_sidebar(self) -> None:
        main = self.query_one(MainScreen)
        main.toggle_sidebar()

    def action_open_settings(self) -> None:
        def on_settings_dismissed(result: None) -> None:
            main = self.query_one(MainScreen)
            sm = self.sandbox_manager
            sidebar = main.query_one("#sidebar")
            if hasattr(sidebar, "update"):
                sidebar.update(
                    sandbox_type=sm.active_sandbox_type,
                    max_duration=sm.max_duration_sec or 10.0,
                    max_memory=sm.max_memory_mb or 256,
                    max_cpus=sm.max_cpus or 1.0,
                    workspace=sm.workspace,
                    is_readonly=sm.readonly,
                )

        self.push_screen(SettingsModal(self.sandbox_manager), on_settings_dismissed)

    def action_export_session(self) -> None:
        main = self.query_one(MainScreen)
        main.export_session()

    def action_clear_session(self) -> None:
        main = self.query_one(MainScreen)
        main.clear_session()

    def watch_active_sandbox_type(self, value: SandboxType | None) -> None:
        try:
            sidebar = self.query_one("#sidebar")
            if hasattr(sidebar, "update"):
                sidebar.update(sandbox_type=value)
        except Exception:
            pass

    def watch_total_cells(self, value: int) -> None:
        try:
            sidebar = self.query_one("#sidebar")
            if hasattr(sidebar, "update"):
                sidebar.update(total_cells=value)
        except Exception:
            pass

    def watch_last_duration(self, value: float) -> None:
        try:
            sidebar = self.query_one("#sidebar")
            if hasattr(sidebar, "update"):
                sidebar.update(last_duration=value)
        except Exception:
            pass
