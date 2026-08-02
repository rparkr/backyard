---
type: Subsystem Design
title: Filesystem Isolation
description: Workspace mounts, gitignore-based path hiding, and file change tracking.
tags:
  - backyard
  - filesystem
  - mounts
  - gitignore
---

# Filesystem Isolation

Sandboxed code only ever sees the host paths explicitly mounted into the sandbox. This
concept covers how the workspace is mounted in each backend, how paths are hidden via
gitignore rules, and how file changes are detected.

## Workspace mounting

The `workspace` parameter accepts directories and individual files, split by
`split_workspace_paths()` (`utils/files.py`): existing files become input files, anything
else is treated as a directory (created with `mkdir(parents=True, exist_ok=True)`).

| Backend | Directory mounting | File mounting |
|---|---|---|
| Monty | `MountDir(host_path, virtual_path="/sandbox/<name>", mode)` | files read into in-memory `MemoryFile`s |
| Container | `--volume <abs>:/sandbox/<name>:rw,z\|ro,z` | `--volume <file>:/sandbox/<name>:...` |

The first workspace directory becomes the sandbox working directory (`/sandbox/<name>`);
with no workspace, the root is `/sandbox`. Container mount mode is `rw,z` or `ro,z`
depending on read-only state — see [Read-Only Mode](read-only-mode.md) for the SELinux
`z` rationale.

## Ignore patterns

Files and directories matching ignore patterns are hidden from sandboxed code — Monty
raises `FileNotFoundError` when code touches them, so `import` and file scans skip them.

- **Always-ignored set** (`utils/files.py::ALWAYS_IGNORED`): `.git`, `.venv`,
  `node_modules`, `__pycache__`, `.pytest_cache`, `.mypy_cache`, `.ruff_cache`.
- **Workspace `.gitignore` files** are parsed and merged in
  (`parse_gitignore()`): blank lines and comments skipped, negation (`!`) patterns are
  dropped, trailing `/` stripped, leading `/` marks an anchored pattern.
- Pattern matching (`GitIgnorePattern.matches`) supports `*`, `?`, and `[...]` globs via
  `fnmatch`, matched against each path component.

In the container, ignored directories remain visible (they are real bind-mounted
directories) but are not on `sys.path`; see [Security Model](security-model.md).

## File change tracking

`FileChangesTracker` (`utils/files.py`) snapshots each workspace directory before an
execution and compares after:

- `get_directory_snapshot()` walks the tree (via `os.scandir` for speed), skipping
  ignore-pattern directories, and records `(size, mtime)` per file.
- `get_file_changes(before, after)` produces a `FileChanges` with `added`, `modified`,
  `deleted`, and a chronological `all_changes` list of `FileChange(path, timestamp,
  change_type)`.
- `FileChanges.merge()` collapses a list of `FileChanges` (e.g. the session history)
  into the latest state per path, with per-path change-type priority for duplicates.

```python
changes = FileChanges.merge([exec.file_changes for exec in history if exec.file_changes])
print(changes.added, changes.modified, changes.deleted)
```

Tracking is always active when workspace directories are configured. File changes gate
Monty→Container conversion: a session with file changes cannot be replayed, so the
upgrade raises `SandboxNotSupportedError` (see [Monty Routing](routing.md)).

## Binary detection

`is_binary()` reads the first 1024 bytes and checks for a null byte — used when reading
input files into Monty `MemoryFile`s so binary content is preserved.

## See also

- [Security Model](security-model.md) — why isolation matters
- [RestrictedOSAccess](../execution/restricted-os-access.md) — where patterns are enforced
- [Sandbox API](sandbox-api.md) — `FileChanges` in `SandboxExecution`
- [Monty Routing](routing.md) — the file-change guard on conversion
- [Sidebar](../user-interface/sidebar.md) — how the TUI shows file changes
