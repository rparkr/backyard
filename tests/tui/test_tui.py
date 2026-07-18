"""Tests for the Textual TUI application."""

from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from backyard.types import (
    FileChanges,
    SandboxExecution,
    SandboxInput,
    SandboxType,
)


def _make_async_run(sb, execution):
    """Create an async run_async that populates history and returns the execution."""

    async def run(code="", **kwargs):
        sb.history.append(execution)
        return execution

    return run


# ── Fixtures ──────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def mock_sandbox():
    """Mock Sandbox to avoid needing real backends in TUI tests."""
    with patch("backyard.tui.sandbox_manager.Sandbox") as mock_cls:
        instance = MagicMock()
        instance.active_sandbox_type = SandboxType.MONTY
        instance.history = []
        instance.max_duration_sec = 10.0
        instance.max_memory_mb = 128
        instance.max_cpus = 1.0
        instance.enable_network = False
        instance.enable_package_cache = False
        instance.image_name = None
        instance.workspace = []
        instance.readonly = False
        instance.track_file_changes = True
        instance.run_async = AsyncMock()
        mock_cls.return_value = instance
        yield mock_cls, instance


@pytest.fixture
def sb(mock_sandbox):
    """Shortcut to the mocked Sandbox instance."""
    return mock_sandbox[1]


def make_execution(
    code: str = "1+1",
    stdout: str = "42\n",
    stderr: str = "",
    result: object = 42,
    success: bool = True,
    duration: float = 0.01,
    file_changes: FileChanges | None = None,
) -> SandboxExecution:
    """Build a SandboxExecution with minimal boilerplate."""
    return SandboxExecution(
        stdout=stdout,
        stderr=stderr,
        result=result,
        exit_code=0 if success else 1,
        duration_sec=duration,
        is_valid_python=True,
        inputs=SandboxInput(code=code),
        file_changes=file_changes or FileChanges(),
    )


# ── App lifecycle ─────────────────────────────────────────────────────────


async def test_app_starts_and_mounts(sb):
    """The app should start without errors and mount all key widgets."""
    from backyard.tui.app import SandboxApp

    app = SandboxApp()
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause()

        assert app.title == "Backyard Sandbox"
        assert app.sub_title == "Interactive Python Sandbox"
        assert app.query("#notebook") is not None
        assert app.query("#sidebar") is not None
        assert app.query("Cell") is not None
        assert app.query("Header") is not None
        assert app.query("SandboxFooter") is not None

        # App reactive defaults
        assert app.active_sandbox_type is None
        assert app.total_cells == 0
        assert app.last_duration == 0.0


# ── Cell input / execution ────────────────────────────────────────────────


async def test_cell_typing(sb):
    """Typing text in a cell should update its TextArea content."""
    from backyard.tui.app import SandboxApp
    from backyard.tui.widgets.cell import Cell

    app = SandboxApp()
    async with app.run_test(size=(120, 36)) as pilot:
        cell = app.query_one(Cell)
        await pilot.pause()

        ta = cell._code_area
        ta.focus()
        await pilot.pause()

        await pilot.press(*"1+1")
        await pilot.pause()

        assert ta.text == "1+1"


async def test_cell_execution_success(sb):
    """Submitting valid code should execute, finalize the cell, and add a new one."""
    from backyard.tui.app import SandboxApp
    from backyard.tui.widgets.cell import Cell

    execution = make_execution(result=42)
    sb.run_async = _make_async_run(sb, execution)

    app = SandboxApp()
    async with app.run_test(size=(120, 36)) as pilot:
        cell = app.query_one(Cell)
        ta = cell._code_area
        ta.focus()
        await pilot.pause()

        await pilot.press(*"1+1")
        await pilot.pause()

        await pilot.press("ctrl+j")
        await pilot.pause()

        # The original cell should now be read-only
        assert cell._code_area.read_only is True
        assert "-read-only" in cell.classes

        # A new editable cell should have been added
        cells = list(app.query(Cell))
        assert len(cells) == 2
        assert cells[1]._code_area.read_only is False

        # App stats should be updated
        assert app.total_cells == 1
        assert app.last_duration == 0.01


async def test_cell_execution_failure(sb):
    """When sandbox execution fails, the cell should show an error."""
    from backyard.tui.app import SandboxApp
    from backyard.tui.widgets.cell import Cell

    execution = make_execution(result=None, success=False, stderr="ZeroDivisionError")
    sb.run_async.return_value = execution

    app = SandboxApp()
    async with app.run_test(size=(120, 36)) as pilot:
        cell = app.query_one(Cell)
        cell._code_area.focus()
        await pilot.pause()

        await pilot.press(*"1/0")
        await pilot.pause()

        await pilot.press("ctrl+j")
        await pilot.pause()

        assert cell._code_area.read_only is True
        # A new cell should still be added after failure
        cells = list(app.query(Cell))
        assert len(cells) == 2


async def test_cell_execution_exception(sb):
    """If the sandbox raises an exception the cell should show an error."""
    from backyard.tui.app import SandboxApp
    from backyard.tui.widgets.cell import Cell

    sb.run_async.side_effect = RuntimeError("Sandbox crashed")

    app = SandboxApp()
    async with app.run_test(size=(120, 36)) as pilot:
        cell = app.query_one(Cell)
        cell._code_area.focus()
        await pilot.pause()

        await pilot.press(*"crash()")
        await pilot.pause()

        await pilot.press("ctrl+j")
        await pilot.pause()

        # Loading indicator should be gone
        assert cell.is_executing is False


async def test_no_execution_while_running(sb):
    """Attempting to execute a second cell while one is running should be ignored."""
    from backyard.tui.app import SandboxApp
    from backyard.tui.widgets.cell import Cell

    app = SandboxApp()
    async with app.run_test(size=(120, 36)) as pilot:
        cell = app.query_one(Cell)
        cell._code_area.focus()
        await pilot.pause()

        await pilot.press(*"1+1")
        await pilot.pause()

        # Use a delayed async function so the first execution doesn't complete
        # while we test the concurrency guard
        async def delayed_run(code="", **kwargs):
            await asyncio.sleep(0.5)
            result = make_execution()
            sb.history.append(result)
            return result

        sb.run_async = delayed_run

        await pilot.press("ctrl+j")
        await pilot.pause(0.05)

        # The guard should prevent a second submit while the first is running
        cells_before = len(list(app.query(Cell)))

        await pilot.press("ctrl+j")
        await pilot.pause(0.05)

        # No new cell should have been added (second submit was ignored)
        assert len(list(app.query(Cell))) == cells_before


# ── Up-arrow recall ───────────────────────────────────────────────────────


async def test_up_arrow_recall(sb):
    """Pressing up on an empty cell should recall the last submitted code."""
    from backyard.tui.app import SandboxApp
    from backyard.tui.widgets.cell import Cell

    execution = make_execution(code="previous_code")
    sb.run_async.return_value = execution

    app = SandboxApp()
    async with app.run_test(size=(120, 36)) as pilot:
        # Execute a cell first
        cell1 = app.query_one(Cell)
        cell1._code_area.focus()
        await pilot.pause()
        await pilot.press(*"previous_code")
        await pilot.pause()
        await pilot.press("ctrl+j")
        await pilot.pause()

        # A new empty cell should exist
        cells = list(app.query(Cell))
        assert len(cells) == 2
        cell2 = cells[1]
        assert cell2._code_area.text == ""

        # Press up on the empty cell
        cell2._code_area.focus()
        await pilot.pause()
        await pilot.press("up")
        await pilot.pause()

        assert cell2._code_area.text == "previous_code"


# ── Sidebar ───────────────────────────────────────────────────────────────


async def test_sidebar_updates_after_execution(sb):
    """Sidebar should reflect sandbox state after code execution."""
    from backyard.tui.app import SandboxApp
    from backyard.tui.widgets.cell import Cell
    from backyard.tui.widgets.sidebar import SandboxSidebar

    execution = make_execution(
        result=42,
        file_changes=FileChanges(added=[Path("foo.py")]),
    )
    sb.run_async = _make_async_run(sb, execution)

    app = SandboxApp()
    async with app.run_test(size=(120, 36)) as pilot:
        cell = app.query_one(Cell)
        cell._code_area.focus()
        await pilot.pause()

        await pilot.press(*"1+1")
        await pilot.pause()
        await pilot.press("ctrl+j")
        await pilot.pause()

        sidebar = app.query_one(SandboxSidebar)
        assert sidebar._total_cells == 1
        assert sidebar._last_duration == 0.01
        assert sidebar._max_duration == 10.0
        assert sidebar._max_memory == 128


async def test_sidebar_toggle(sb):
    """Ctrl+B should toggle sidebar visibility."""
    from backyard.tui.app import SandboxApp
    from backyard.tui.widgets.sidebar import SandboxSidebar

    app = SandboxApp()
    async with app.run_test(size=(120, 36)) as pilot:
        sidebar = app.query_one(SandboxSidebar)

        assert sidebar.collapsed is False

        await pilot.press("ctrl+b")
        await pilot.pause()
        assert sidebar.collapsed is True

        await pilot.press("ctrl+b")
        await pilot.pause()
        assert sidebar.collapsed is False


# ── Settings modal ────────────────────────────────────────────────────────


async def test_settings_modal_opens_and_closes(sb):
    """Ctrl+S should open the settings modal, Escape should close it."""
    from backyard.tui.app import SandboxApp
    from backyard.tui.screens.settings import SettingsModal

    app = SandboxApp()
    async with app.run_test(size=(120, 36)) as pilot:
        assert app.screen.__class__.__name__ != "SettingsModal"

        await pilot.press("ctrl+s")
        await pilot.pause()

        assert isinstance(app.screen, SettingsModal)

        await pilot.press("escape")
        await pilot.pause()

        assert not isinstance(app.screen, SettingsModal)


async def test_settings_apply_valid_values(sb):
    """Applying valid settings should update sandbox config values."""
    from backyard.tui.app import SandboxApp
    from backyard.tui.screens.settings import SettingsModal

    app = SandboxApp()
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert isinstance(app.screen, SettingsModal)

        from textual.widgets import Input

        duration_input = app.screen.query_one("#input-duration", Input)
        duration_input.focus()
        await pilot.pause()

        # Clear and type new value
        current = duration_input.value
        for _ in current:
            await pilot.press("backspace")
        await pilot.press(*"30")
        await pilot.pause()

        # Tab to Apply button and press Enter
        for _ in range(7):
            await pilot.press("tab")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()

        assert app.sandbox_manager.max_duration_sec == 30.0


async def test_settings_cancel_discards_changes(sb):
    """Cancelling settings should discard any changes."""
    from backyard.tui.app import SandboxApp

    app = SandboxApp()
    async with app.run_test(size=(120, 36)) as pilot:
        assert app.sandbox_manager.max_duration_sec == 10.0

        await pilot.press("ctrl+s")
        await pilot.pause()

        from textual.widgets import Input

        duration_input = app.screen.query_one("#input-duration", Input)
        duration_input.focus()
        await pilot.pause()
        current = duration_input.value
        for _ in current:
            await pilot.press("backspace")
        await pilot.press(*"50")
        await pilot.pause()

        # Tab to Cancel button and press Enter
        for _ in range(8):
            await pilot.press("tab")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()

        assert app.sandbox_manager.max_duration_sec == 10.0


async def test_settings_reset_to_defaults(sb):
    """Reset to Defaults should restore all fields to the factory defaults."""
    from backyard.tui.app import SandboxApp

    app = SandboxApp()
    # Change a value first
    app.sandbox_manager.max_duration_sec = 99.0
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.press("ctrl+s")
        await pilot.pause()

        # Tab from duration Input to Reset button and press Enter
        for _ in range(9):
            await pilot.press("tab")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()

        from textual.widgets import Input

        duration_input = app.screen.query_one("#input-duration", Input)
        assert duration_input.value == "10.0"


# ── Export ────────────────────────────────────────────────────────────────


async def test_export_with_cells(sb):
    """Exporting with executed cells should write a .py file."""
    from backyard.tui.app import SandboxApp
    from backyard.tui.widgets.cell import Cell
    from backyard.tui.screens.dialogs import ExportDialog

    execution = make_execution(code="print('hello')")
    sb.run_async = _make_async_run(sb, execution)

    app = SandboxApp()
    async with app.run_test(size=(120, 36)) as pilot:
        # Execute a cell first
        cell = app.query_one(Cell)
        cell._code_area.focus()
        await pilot.pause()
        await pilot.press(*"print('hello')")
        await pilot.pause()
        await pilot.press("ctrl+j")
        await pilot.pause()

        with tempfile.TemporaryDirectory() as tmp:
            export_path = Path(tmp) / "session.py"

            await pilot.press("ctrl+e")
            await pilot.pause()

            assert isinstance(app.screen, ExportDialog)

            path_input = app.screen.query_one("#export-path")
            path_input.focus()
            await pilot.pause()
            current = path_input.value
            for _ in current:
                await pilot.press("backspace")
            await pilot.press(*str(export_path))
            await pilot.pause()

            # Tab to Export button and press Enter
            await pilot.press("tab")
            await pilot.pause()
            await pilot.press("enter")
            await pilot.pause()

            assert export_path.exists()
            content = export_path.read_text()
            assert "# %%" in content
            assert "print('hello')" in content


async def test_export_no_cells(sb):
    """Exporting without executed cells should notify the user."""
    from backyard.tui.app import SandboxApp

    app = SandboxApp()
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.press("ctrl+e")
        await pilot.pause()

        # No ExportDialog should appear (no cells to export)
        from backyard.tui.screens.dialogs import ExportDialog

        assert not isinstance(app.screen, ExportDialog)


async def test_export_cancel(sb):
    """Cancelling the export dialog should not write any file."""
    from backyard.tui.app import SandboxApp
    from backyard.tui.widgets.cell import Cell
    from backyard.tui.screens.dialogs import ExportDialog

    execution = make_execution(code="x=1")
    sb.run_async = _make_async_run(sb, execution)

    app = SandboxApp()
    async with app.run_test(size=(120, 36)) as pilot:
        cell = app.query_one(Cell)
        cell._code_area.focus()
        await pilot.pause()
        await pilot.press(*"x=1")
        await pilot.pause()
        await pilot.press("ctrl+j")
        await pilot.pause()

        await pilot.press("ctrl+e")
        await pilot.pause()
        assert isinstance(app.screen, ExportDialog)

        # Tab from path Input to Cancel button and press Enter
        await pilot.press("tab")
        await pilot.pause()
        await pilot.press("tab")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()

        assert not isinstance(app.screen, ExportDialog)


# ── Clear session ─────────────────────────────────────────────────────────


async def test_clear_confirm_clears_cells(sb):
    """Confirming the clear dialog should remove all cells and reset state."""
    from backyard.tui.app import SandboxApp
    from backyard.tui.widgets.cell import Cell
    from backyard.tui.screens.dialogs import ConfirmDialog

    execution = make_execution()
    sb.run_async = _make_async_run(sb, execution)

    app = SandboxApp()
    async with app.run_test(size=(120, 36)) as pilot:
        # Execute a cell to create history
        cell = app.query_one(Cell)
        cell._code_area.focus()
        await pilot.pause()
        await pilot.press(*"1+1")
        await pilot.pause()
        await pilot.press("ctrl+j")
        await pilot.pause()

        assert len(list(app.query(Cell))) == 2

        await pilot.press("ctrl+l")
        await pilot.pause()

        assert isinstance(app.screen, ConfirmDialog)

        # Tab to Confirm button (first focusable in ConfirmDialog) and press Enter
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        await pilot.pause(0.5)

        # Should have one empty cell again
        cells = list(app.query(Cell))
        assert len(cells) == 1
        assert cells[0]._code_area.text == ""
        assert app.total_cells == 0


async def test_clear_cancel_keeps_cells(sb):
    """Cancelling the clear dialog should leave cells intact."""
    from backyard.tui.app import SandboxApp
    from backyard.tui.widgets.cell import Cell
    from backyard.tui.screens.dialogs import ConfirmDialog

    execution = make_execution()
    sb.run_async.return_value = execution

    app = SandboxApp()
    async with app.run_test(size=(120, 36)) as pilot:
        cell = app.query_one(Cell)
        cell._code_area.focus()
        await pilot.pause()
        await pilot.press(*"1+1")
        await pilot.pause()
        await pilot.press("ctrl+j")
        await pilot.pause()

        cell_count_before = len(list(app.query(Cell)))

        await pilot.press("ctrl+l")
        await pilot.pause()
        assert isinstance(app.screen, ConfirmDialog)

        # First button is Confirm, Tab once to reach Cancel, then Enter
        await pilot.press("tab")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()

        assert len(list(app.query(Cell))) == cell_count_before


# ── Read-only behavior ────────────────────────────────────────────────────


async def test_cell_becomes_read_only_after_execution(sb):
    """After execution the cell's TextArea should be read-only."""
    from backyard.tui.app import SandboxApp
    from backyard.tui.widgets.cell import Cell

    execution = make_execution()
    sb.run_async.return_value = execution

    app = SandboxApp()
    async with app.run_test(size=(120, 36)) as pilot:
        cell = app.query_one(Cell)
        cell._code_area.focus()
        await pilot.pause()
        await pilot.press(*"test_code")
        await pilot.pause()

        assert cell._code_area.read_only is False

        await pilot.press("ctrl+j")
        await pilot.pause()

        assert cell._code_area.read_only is True
        assert "-read-only" in cell.classes

        # New cell should be editable
        new_cell = list(app.query(Cell))[1]
        assert new_cell._code_area.read_only is False


# ── Output rendering ──────────────────────────────────────────────────────


async def test_stdout_rendered_in_output(sb):
    """Cell stdout should appear in the output area after execution."""
    from backyard.tui.app import SandboxApp
    from backyard.tui.widgets.cell import Cell

    execution = make_execution(stdout="hello\nworld\n")
    sb.run_async.return_value = execution

    app = SandboxApp()
    async with app.run_test(size=(120, 36)) as pilot:
        cell = app.query_one(Cell)
        cell._code_area.focus()
        await pilot.pause()

        await pilot.press(*"print('hello')")
        await pilot.pause()
        await pilot.press("ctrl+j")
        await pilot.pause()

        output = cell._output_area
        assert len(output.children) > 0
        stdout_static = output.children[0]
        assert "hello" in stdout_static._Static__content


async def test_result_as_dict_renders_as_tree(sb):
    """A dict result should produce a Tree widget."""
    from textual.widgets import Tree
    from backyard.tui.app import SandboxApp
    from backyard.tui.widgets.cell import Cell

    execution = make_execution(result={"key": "value"})
    sb.run_async.return_value = execution

    app = SandboxApp()
    async with app.run_test(size=(120, 36)) as pilot:
        cell = app.query_one(Cell)
        cell._code_area.focus()
        await pilot.pause()

        await pilot.press(*'{"key": "value"}')
        await pilot.pause()
        await pilot.press("ctrl+j")
        await pilot.pause()

        tree = cell._output_area.query(Tree)
        assert len(tree) > 0


async def test_failed_execution_shows_error(sb):
    """A failed execution should show error styling in the output."""
    from backyard.tui.app import SandboxApp
    from backyard.tui.widgets.cell import Cell

    execution = make_execution(success=False, stderr="error message")
    sb.run_async.return_value = execution

    app = SandboxApp()
    async with app.run_test(size=(120, 36)) as pilot:
        cell = app.query_one(Cell)
        cell._code_area.focus()
        await pilot.pause()

        await pilot.press(*"bad code")
        await pilot.pause()
        await pilot.press("ctrl+j")
        await pilot.pause()

        # Output area should contain an error widget
        assert len(cell._output_area.children) > 0


# ── SandboxManager unit tests ─────────────────────────────────────────────


async def test_sandbox_manager_execute_delegates_to_sandbox(sb):
    """SandboxManager.execute_code should delegate to Sandbox.run_async."""
    from backyard.tui.sandbox_manager import SandboxManager

    sm = SandboxManager()
    expected = make_execution()
    sb.run_async.return_value = expected

    result = await sm.execute_code("test code")

    sb.run_async.assert_awaited_once_with("test code")
    assert result is expected


async def test_sandbox_manager_clear(sb):
    """SandboxManager.clear should delegate to Sandbox.clear."""
    from backyard.tui.sandbox_manager import SandboxManager

    sm = SandboxManager()
    sm.clear()
    sb.clear.assert_called_once()


async def test_sandbox_manager_properties(sb):
    """SandboxManager properties should mirror Sandbox properties."""
    from backyard.tui.sandbox_manager import SandboxManager

    sm = SandboxManager()

    assert sm.active_sandbox_type == SandboxType.MONTY
    assert sm.max_duration_sec == 10.0
    assert sm.max_memory_mb == 128
    assert sm.max_cpus == 1.0

    sm.max_duration_sec = 30.0
    assert sb.max_duration_sec == 30.0

    sb.active_sandbox_type = SandboxType.CONTAINER
    assert sm.active_sandbox_type == SandboxType.CONTAINER
