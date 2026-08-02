---
type: Subsystem Design
title: Session Export
description: Exporting executed cells to a Python file and clearing the session.
tags:
  - backyard
  - tui
  - export
---

# Session Export

`MainScreen.export_session()` (triggered by `Ctrl+E`) writes every executed cell to a
plain Python file, and `clear_session()` (`Ctrl+L`) resets the notebook.

## Export flow

1. If the history is empty, a "No cells to export" warning is shown.
2. `ExportDialog` (`tui/screens/dialogs.py`) asks for a path, defaulting to
   `sandbox_session.py`.
3. On confirm, history is iterated in order; each cell's code is written with a
   `# %%` cell separator (the same marker VS Code's Python extension and Jupyter
   `.py` files use, so the export opens directly in those tools):

```python
# %%
print("hello")

# %%
import pandas as pd
```

4. Success or failure is reported via a notification; the dialog is dismissed with
   `None` (or Escape) to cancel.

Only executed cells are exported — the empty trailing input cell is not part of the
history. `SandboxExecution.inputs` holds each cell's code.

## Clear flow

`Ctrl+L` shows a `ConfirmDialog` ("Clear all cells?") with a red Confirm button.
Confirming:

1. `SandboxManager.clear()` resets the underlying sandbox state (and history)
2. the notebook's cells are removed and replaced with a single fresh empty cell
3. sidebar stats (`total_cells`, `last_duration`, file changes) are zeroed

## Design notes

- Export is **lossless w.r.t. code but not output**: comments, results, and errors are
  intentionally not written — the `.py` is meant to be re-runnable, not a transcript.
- `# %%` separators make the export immediately compatible with VS Code and Jupyter
  rather than inventing a new format.
- Both dialogs are `ModalScreen`s returning typed values (`bool`, `str | None`),
  keeping callback plumbing simple.

## See also

- [Application Overview](app-overview.md) — the `Ctrl+E` / `Ctrl+L` bindings
- [Notebook Interface](notebook-interface.md) — where cells come from
- [Sandbox API](../architecture/sandbox-api.md) — history and `inputs`
