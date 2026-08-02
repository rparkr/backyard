---
type: Subsystem Design
title: Notebook Interface
description: Cell widget, submission flow, and keyboard interaction in the TUI notebook.
tags:
  - backyard
  - tui
  - notebook
  - cell
---

# Notebook Interface

The main screen (`tui/screens/main.py`) is a horizontal split: a `SandboxSidebar` on
the left and a `VerticalScroll` notebook on the right containing `Cell` widgets
(`tui/widgets/cell.py`). The notebook starts with a single empty cell.

## Cell anatomy

Each `Cell` has:

- a numbered code editor (`TextArea` in Python mode, line numbers, indent behavior),
  wrapped in a bordered box whose title shows the cell number and whose subtitle shows
  the last execution duration (e.g. `0.032s`)
- a hidden output container that appears only when the cell has output

The cell border communicates state:

| State | Border |
|---|---|
| Editable | accent color |
| Executing (`-loading`) | warning color |
| Executed (`-read-only`) | dim gray |

## Submission flow

```mermaid
sequenceDiagram
    participant U as User
    participant C as Cell
    participant M as MainScreen
    participant S as SandboxManager
    U->>C: Ctrl+J
    C->>M: Submitted(code)
    M->>S: execute_code(code)
    S-->>M: SandboxExecution
    M->>C: finalize(execution)
    M->>M: mount new empty Cell, focus it
```

1. `Ctrl+J` (or `Ctrl+Enter`) submits the cell text as a `Submitted` message.
2. `MainScreen` rejects the submission with a warning if another cell is still running.
3. The cell enters loading state, then `SandboxManager.execute_code` awaits
   `sandbox.run_async(code)`.
4. On completion the cell becomes read-only, its border shows the duration, and
   `render_output` fills the output area.
5. A fresh empty cell is mounted below and focused, and the notebook scrolls to the
   bottom — this is how the "notebook" naturally sequences work.

## Keyboard behavior

- **Up arrow on an empty cell**: pressing Up on the first line of an empty cell emits
  `RecallRequested`; the cell is replaced with the last submitted code (a poor-man's
  history recall). Up on non-empty text moves the cursor up a line instead.
- **Concurrent execution**: submitting while a cell runs only warns; no queueing.

## Read-only cells

Executed cells are immutable (`TextArea.read_only = True`, `-read-only` class). To
rerun modified code, copy it into the current cell. This keeps history faithful:
a cell always reflects exactly what was executed.

## See also

- [Application Overview](app-overview.md) — bindings and app structure
- [Output Rendering](output-rendering.md) — what fills the output container
- [Sandbox API](../architecture/sandbox-api.md) — what `run_async` returns
- [History Replay](../architecture/history-replay.md) — what happens on backend switches
