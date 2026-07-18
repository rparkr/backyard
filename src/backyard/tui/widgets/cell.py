from __future__ import annotations
from typing import Iterable

from textual.binding import Binding
from textual.containers import Vertical
from textual.events import Key
from textual.message import Message
from textual.reactive import reactive
from textual.widgets import TextArea
from textual.widget import Widget

from backyard.types import SandboxExecution

from backyard.tui.widgets.output import render_output


class Cell(Widget):
    DEFAULT_CSS = """
    Cell {
        height: auto;
        margin: 0 1 1 1;
        layout: vertical;
    }
    .code-wrapper {
        border: tall $primary;
        border-title-align: left;
        height: auto;
        background: #000000;
        padding: 0 2;
    }
    Cell.-read-only .code-wrapper {
        border: tall #333333;
    }
    Cell.-loading .code-wrapper {
        border: tall $warning;
    }
    Cell TextArea {
        height: 10;
        background: #000000;
        border: none;
    }
    .cell-output-container {
        height: 10;
        overflow-y: auto;
        background: #080c10;
        margin-top: 1;
        padding: 1 2;
    }
    .cell-output-container > .stdout {
        height: auto;
    }
    Cell TextArea:focus {
        border: none;
    }
    """

    BINDINGS = [
        Binding("ctrl+j", "submit", "Execute", show=True, priority=True),
        Binding("ctrl+enter", "submit", "Submit", show=True, priority=True),
    ]

    cell_number: reactive[int] = reactive(1)
    is_executing: reactive[bool] = reactive(False)

    class Submitted(Message):
        def __init__(self, code: str) -> None:
            super().__init__()
            self.code = code

    class RecallRequested(Message):
        pass

    def __init__(self, code: str = "", cell_number: int = 1) -> None:
        super().__init__()
        self._code = code
        self.cell_number = cell_number

    def compose(self) -> Iterable[Widget]:
        with Vertical(classes="code-wrapper", id="code-wrapper"):
            self._code_area = TextArea.code_editor(
                language="python",
                tab_behavior="indent",
                show_line_numbers=True,
                highlight_cursor_line=True,
                placeholder="# Type Python code here, then press Ctrl+J (or Ctrl+Enter) to execute it...",
                id="cell-code",
            )
            self._code_area.text = self._code
            yield self._code_area

        self._output_area = Vertical(id="cell-output", classes="cell-output-container")
        self._output_area.display = False
        yield self._output_area

    def on_mount(self) -> None:
        self._update_border_title()

    def watch_cell_number(self, value: int) -> None:
        self._update_border_title()

    def _update_border_title(self) -> None:
        try:
            wrapper = self.query_one("#code-wrapper")
            wrapper.border_title = f"[ {self.cell_number} ]"
        except Exception:
            pass

    def on_key(self, event: Key) -> None:
        if event.key == "up":
            if not self._code_area.text.strip() and self._code_area.cursor_location == (
                0,
                0,
            ):
                event.stop()
                self.post_message(self.RecallRequested())
            elif self._code_area.cursor_location[0] > 0:
                event.stop()
                row, col = self._code_area.cursor_location
                self._code_area.cursor_location = (row - 1, col)

    def action_submit(self) -> None:
        code = self._code_area.text
        if code.strip():
            self.post_message(self.Submitted(code))

    @property
    def code(self) -> str:
        return self._code_area.text

    def finalize(self, execution: SandboxExecution) -> None:
        self.is_executing = False
        self._code_area.read_only = True
        self.add_class("-read-only")

        try:
            wrapper = self.query_one("#code-wrapper")
            if execution.duration_sec is not None:
                wrapper.border_subtitle = f"{execution.duration_sec:.3f}s"
        except Exception:
            pass

        widgets = render_output(execution)
        if widgets:
            self._output_area.display = True
            self._output_area.remove_children()
            for w in widgets:
                self._output_area.mount(w)
        else:
            self._output_area.display = False

    def set_loading(self, loading: bool) -> None:
        self.is_executing = loading
        if loading:
            self.add_class("-loading")
        else:
            self.remove_class("-loading")

    def set_code(self, code: str) -> None:
        self._code_area.text = code
