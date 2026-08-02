---
type: Subsystem Design
title: RestrictedOSAccess
description: The filesystem enforcement layer for the Monty backend.
tags:
  - backyard
  - monty
  - filesystem
  - security
---

# RestrictedOSAccess

`RestrictedOSAccess` (`monty_sandbox.py`) extends `pydantic_monty.OSAccess` and
overrides `dispatch()` to intercept every filesystem operation the sandboxed code
performs. It enforces two policies:

1. **Read-only mode** — block write operations when enabled.
2. **Path hiding** — raise `FileNotFoundError` for paths matching gitignore-style
   ignore patterns.

## Write blocking

When `_readonly` is set, any operation whose name is in `_WRITE_OPS` raises
`PermissionError` before touching the filesystem:

```python
_WRITE_OPS = frozenset({
    "write", "writev", "mkdir", "makedirs", "remove", "unlink", "rmdir",
    "removedirs", "rename", "replace", "chmod", "chown", "lchmod",
    "truncate", "ftruncate", "symlink", "link", "sendfile",
})
```

The flag is per-instance and read at dispatch time, so toggling read-only mode
(`grant_write_access()` / `revoke_write_access()`) is a flag flip with no session
recreation.

## Path hiding

Every positional/keyword path argument is checked against the ignore patterns. A path
is hidden when *any* component matches a pattern:

```python
def _has_ignored(path):
    parts = PurePosixPath(path).parts
    for part in parts[1:]:                      # skip the root
        for pat in self._ignore_patterns:
            if pat.anchored and i != 1:         # anchored = root-level only
                continue
            if pat.matches(part):
                return True
```

Anchored patterns (starting with `/` in `.gitignore`) match only the first component
below the root; unanchored patterns match any component. Hidden paths raise
`FileNotFoundError`, which makes `import` fail naturally and directory scans skip
ignored entries.

Pattern sources: the `ALWAYS_IGNORED` set (`.git`, `.venv`, `node_modules`,
`__pycache__`, ...) plus parsed `.gitignore` files from workspace directories. See
[Filesystem Isolation](../architecture/filesystem-isolation.md).

## Setup per execution

`_setup_os_access()` builds the layer per call:

- **Input files** → `MemoryFile`s (binary content preserved via `is_binary()`).
- **`root_dir`** → `/sandbox`, or `/sandbox/<first workspace dir>` when a workspace is
  configured (the same virtual layout the container uses).
- **`environ`** → the `env_vars` passed to `run()`.
- **`ignore_patterns`** → collected always-ignored + gitignore patterns.
- **`readonly`** → current read-only state.

## Design notes

- Non-write operations delegate to `super().dispatch()`, preserving upstream behavior.
- The casing of Monty's `'Open'`→`'open'` change in v0.0.19 is a no-op here because
  `_WRITE_OPS` uses neither.
- Hiding is advisory against accidental access, not a formal isolation boundary —
  Monty runs in its own subprocess, but the OS layer cannot stop all information
  disclosure (e.g. timing). See [Security Model](../architecture/security-model.md).

## See also

- [MontySandbox](monty-sandbox.md) — how the layer is used per execution
- [Read-Only Mode](../architecture/read-only-mode.md) — the read-only policy
- [Filesystem Isolation](../architecture/filesystem-isolation.md) — pattern parsing and sources
- [Security Model](../architecture/security-model.md) — where this fits
