from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label


class ConfirmDialog(ModalScreen[bool]):
    DEFAULT_CSS = """
    ConfirmDialog {
        align: center middle;
    }
    ConfirmDialog > #confirm-dialog {
        width: 40;
        height: auto;
        padding: 1 2;
        background: $surface;
        border: thick $error;
    }
    ConfirmDialog Horizontal {
        height: auto;
        margin: 1 0 0 0;
    }
    ConfirmDialog Button {
        margin: 0 1 0 0;
    }
    """

    def __init__(self, title: str, confirm_label: str = "Confirm") -> None:
        super().__init__()
        self._title = title
        self._confirm_label = confirm_label

    def compose(self) -> ComposeResult:
        with Vertical(id="confirm-dialog"):
            yield Label(self._title)
            with Horizontal():
                yield Button(self._confirm_label, variant="error", id="btn-confirm")
                yield Button("Cancel", id="btn-cancel")

    def key_escape(self) -> None:
        self.dismiss(False)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "btn-confirm":
            self.dismiss(True)
        else:
            self.dismiss(False)


class ExportDialog(ModalScreen[str | None]):
    DEFAULT_CSS = """
    ExportDialog {
        align: center middle;
    }
    ExportDialog > #export-dialog {
        width: 50;
        height: auto;
        padding: 1 2;
        background: $surface;
        border: thick $primary;
    }
    ExportDialog Horizontal {
        height: auto;
        margin: 1 0 0 0;
    }
    ExportDialog Button {
        margin: 0 1 0 0;
    }
    """

    def compose(self) -> ComposeResult:
        with Vertical(id="export-dialog"):
            yield Label("[bold]Export Session[/bold]")
            yield Input(
                value="sandbox_session.py",
                placeholder="Enter export path",
                id="export-path",
            )
            with Horizontal():
                yield Button("Export", variant="primary", id="btn-export")
                yield Button("Cancel", id="btn-cancel")

    def key_escape(self) -> None:
        self.dismiss(None)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "btn-export":
            path = self.query_one("#export-path", Input).value.strip()
            self.dismiss(path or None)
        else:
            self.dismiss(None)
