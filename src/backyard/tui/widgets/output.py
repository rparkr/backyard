from __future__ import annotations

from typing import Any

from textual.widgets import Static, Tree, DataTable
from textual.widget import Widget

from backyard.types import SandboxExecution


def render_output(execution: SandboxExecution) -> list[Widget]:
    widgets: list[Widget] = []

    if execution.stdout:
        widgets.append(Static(execution.stdout, classes="stdout"))

    if execution.stderr:
        widgets.append(Static(execution.stderr, classes="stderr"))

    result = execution.result
    if result is not None:
        result_widget = _render_result(result)
        if result_widget is not None:
            widgets.append(result_widget)

    if execution.failed:
        error_widget = _render_error(execution)
        if error_widget is not None:
            widgets.append(error_widget)

    # Render file changes under the execution if there are any
    if execution.file_changes and (
        execution.file_changes.added
        or execution.file_changes.modified
        or execution.file_changes.deleted
    ):
        changes_parts: list[str] = []
        for f in execution.file_changes.added:
            changes_parts.append(f"[green]+ {f}[/green]")
        for f in execution.file_changes.modified:
            changes_parts.append(f"[yellow]~ {f}[/yellow]")
        for f in execution.file_changes.deleted:
            changes_parts.append(f"[red]- {f}[/red]")
        if changes_parts:
            widgets.append(
                Static(
                    "[bold]File Changes:[/bold]\n" + "\n".join(changes_parts),
                    classes="file-changes",
                )
            )

    return widgets


def _render_result(result: Any) -> Widget | None:
    if isinstance(result, dict):
        return _render_dict(result)
    if isinstance(result, list):
        return _render_list(result)
    return Static(repr(result), classes="result-text")


def _render_dict(data: dict) -> Widget:
    tree: Tree[Any] = Tree("dict")
    _populate_tree(data, tree.root)
    tree.root.expand()
    return tree


def _populate_tree(data: Any, parent: Any) -> None:
    if isinstance(data, dict):
        for key, value in data.items():
            label = str(key)
            if isinstance(value, (dict, list)):
                branch = parent.add(label)
                _populate_tree(value, branch)
                branch.expand()
            else:
                parent.add_leaf(f"{label}: {repr(value)}")
    elif isinstance(data, list):
        for i, item in enumerate(data):
            label = f"[{i}]"
            if isinstance(item, (dict, list)):
                branch = parent.add(label)
                _populate_tree(item, branch)
            else:
                parent.add_leaf(f"{label}: {repr(item)}")


def _render_list(data: list) -> Widget:
    table = DataTable(classes="result-table")
    table.add_column("#")
    table.add_column("Value")
    for i, item in enumerate(data):
        if isinstance(item, (dict, list)):
            table.add_row(str(i), repr(item))
        else:
            table.add_row(str(i), str(item))
    return table


def _render_error(execution: SandboxExecution) -> Widget:
    parts: list[str] = []
    if execution.errors:
        for err in execution.errors:
            parts.append(f"[bold red]Error:[/bold red] {err}")
    elif not execution.success:
        if execution.timed_out:
            parts.append("[bold red]Execution timed out[/bold red]")
        elif execution.memory_limit_hit:
            parts.append("[bold red]Memory limit exceeded[/bold red]")
        elif execution.stderr:
            parts.append("[bold red]Execution failed[/bold red]")
    else:
        parts.append("[bold red]Execution failed[/bold red]")
    return Static("\n".join(parts), classes="execution-error")
