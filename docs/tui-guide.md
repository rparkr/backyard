# TUI Guide

The TUI (Terminal User Interface) provides a notebook-style environment for interacting with backyard sandboxes interactively, without writing any Python code.

## Installation

The TUI requires the `[tui]` extra:

```shell
uv add "backyard[tui]"
```

## Launching

```shell
backyard
```

The TUI starts a sandbox in Monty mode (with read-only access and your current working directory mounted as the workspace). As you write code that requires container features, it upgrades transparently.

## Interface overview

The TUI has three main areas:

- **Notebook** — The central workspace. Each cell contains a Python code editor and an output area below it.
- **Sidebar** — A collapsible panel on the right showing sandbox status, resources, workspace paths, file changes, and cell stats.
- **Footer** — Shows available key bindings.

## Writing and executing code

Each cell is a Python editor with line numbers and syntax highlighting. Type your code and press `Ctrl+J` or `Ctrl+Enter` to execute.

```python
# In cell [1]:
import math
print(f"pi = {math.pi}")
```

After execution the cell becomes read-only, its border shows the execution duration, and output (stdout, stderr, return values) appears below. A new empty cell is created and focused automatically.

### Execution output

The TUI renders different result types visually:

| Type | Rendering |
|------|-----------|
| `stdout` | Plain text (green) |
| `stderr` | Plain text (yellow) |
| `dict` | Expandable tree widget |
| `list` | Data table with index and value columns |
| `None` | No output |
| Other values | `repr()` text |
| Errors | Labeled error messages in red |
| Timeouts / memory limits | Dedicated error messages |

File changes (if tracking is enabled) are shown below the output with `+` for added, `~` for modified, and `-` for deleted files.

## Sidebar

Toggle the sidebar with `Ctrl+B`. It shows:

- **Status** — Active backend type (`Monty` or `Container`) and read-only/read-write mode
- **Resources** — Duration limit, memory limit, CPUs
- **Workspace** — Mounted workspace paths
- **File Changes** — Summary of file changes from the last execution
- **Stats** — Total cell count and last execution duration

## Settings

Press `Ctrl+S` to open the settings modal where you can configure:

| Setting | Type | Default | Description |
|---------|------|---------|-------------|
| Timeout | Number (seconds) | 10 | Max execution time per call |
| Memory | Integer (MB) | 128 | Max memory |
| CPUs | Number | 1.0 | Max CPUs (container only) |
| Network | Switch | Off | Network access (container only) |
| Package Cache | Switch | Off | Cache PyPI downloads (container only) |
| Read-only | Switch | On | Prevent file writes |
| Workspace Paths | Comma-separated | Current directory | Directories/files to mount |

Changes take effect immediately after clicking Apply. Note that some settings (like workspace paths) take full effect only after sandbox upgrade or restart.

## Exporting sessions

Press `Ctrl+E` to export all executed cells to a `.py` file. The export uses `# %%` cell separators, making it compatible with VS Code and Jupyter notebooks.

```shell
# The exported file looks like:
# %%
x = 42
# %%
print(x * 2)
```

## Session management

- **Clearing** (`Ctrl+L`) — Resets the sandbox state and removes all cells, with a confirmation dialog.
- **Recall last code** — With an empty cell focused, press the Up arrow key to re-populate the editor with the previously submitted code.
- **Quitting** — Press `Ctrl+C` in the terminal to exit. The sandbox is cleaned up automatically.

## Backend awareness

The sidebar shows which backend is active. When you first launch, it shows `Monty`. If you run code that requires a container (third-party imports, class definitions, etc.), it upgrades and the sidebar updates to `Container`. All previous state and variables are preserved during the upgrade.

```python
# Starts on Monty — sidebar shows "Monty"
result = 42

# Triggers upgrade — sidebar now shows "Container"
import numpy as np
```
