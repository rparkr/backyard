---
type: Subsystem Design
title: Output Rendering
description: How execution results, errors, and file changes are rendered in a cell.
tags:
  - backyard
  - tui
  - rendering
---

# Output Rendering

`render_output(execution)` (`tui/widgets/output.py`) converts a `SandboxExecution`
into a list of Textual widgets mounted into the cell's output container. Sections
appear in a fixed order:

1. **stdout** — plain `Static` in the stdout color (soft green)
2. **stderr** — plain `Static` in the stderr color (amber)
3. **result** — the last expression's value, rendered by type
4. **error** — a red error block when the execution failed
5. **file changes** — a `File Changes:` block (green `+`, yellow `~`, red `-`)

## Result rendering

The result is duck-typed through the sandbox's JSON serialization, so what arrives in
`execution.result` is usually a plain Python value:

| Result type | Widget |
|---|---|
| `dict` | collapsed-but-expandable `Tree` (nested dicts/lists become branches) |
| `list` | `DataTable` with `#` and `Value` columns |
| anything else | `Static(repr(result))` |

Nested structures are expanded eagerly (branches start expanded) so a quick scan of the
data is possible without keyboard navigation. Large DataFrames arrive as JSON and would
be large lists — the container response is truncated by
[max_output_bytes](../execution/daemon-protocol.md) before that becomes a rendering
problem.

## Error rendering

When `execution.failed`, the block shows, in order of specificity:

- each formatted error from `execution.errors`
- `Execution timed out`
- `Memory limit exceeded`
- `Execution failed` (otherwise)

The block is styled red (`execution-error`) and padded for readability.

## File changes

Per-execution `FileChanges` are appended as a bordered block listing added, modified,
and deleted files. The sidebar additionally shows the session-wide merged view — see
[Sidebar](sidebar.md).

## Design notes

- Output is **immutable text/structured widgets, not a live terminal**: no repl-style
  scrolling backlog; each cell's output is stable after execution, which keeps the
  notebook usable with a screen reader and easy to export.
- Widgets are re-mounted on each finalize; the output container stays hidden until
  there is something to show.

## See also

- [Notebook Interface](notebook-interface.md) — where the widgets are mounted
- [Sandbox API](../architecture/sandbox-api.md) — `SandboxExecution` fields
- [Daemon Protocol](../execution/daemon-protocol.md) — result serialization and truncation
