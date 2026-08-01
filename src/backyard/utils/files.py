"""File operations, gitignore parsing, and change tracking.

Provides:
  - `.gitignore` pattern parsing and path matching
  - File change tracking across workspace directories
  - Binary file detection
  - Workspace path splitting
  - Read-only error detection
"""

from __future__ import annotations

import datetime
import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from backyard.utils import get_logger

logger = get_logger(__name__)

ALWAYS_IGNORED = frozenset(
    {
        ".git",
        ".venv",
        "node_modules",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
    }
)


@dataclass(frozen=True)
class GitIgnorePattern:
    """A single pattern from a `.gitignore` file.

    Attributes:
        pattern: The glob pattern string (e.g. `*.pyc`, `/build`).
        anchored: Whether the pattern is anchored to the directory root
            (i.e. starts with `/`).
    """

    pattern: str
    anchored: bool = False

    def matches(self, path_component: str) -> bool:
        """Check if a single path component matches this gitignore pattern.

        Supports `*`, `?`, and `[...]` glob wildcards.

        Args:
            path_component: A single path segment (e.g. `__pycache__`).

        Returns:
            True if the component matches this pattern.
        """
        if "*" in self.pattern or "?" in self.pattern or "[" in self.pattern:
            import fnmatch

            return fnmatch.fnmatch(path_component, self.pattern)
        return path_component == self.pattern


def parse_gitignore(gitignore_path: Path) -> set[GitIgnorePattern]:
    """Parse a `.gitignore` file and return a set of `GitIgnorePattern`.

    Strips blank lines, comments (`#`), negation patterns (`!`), and
    trailing slashes. Leading `/` marks the pattern as anchored.

    Args:
        gitignore_path: Path to a `.gitignore` file.

    Returns:
        Set of `GitIgnorePattern` instances parsed from the file.
        Returns an empty set if the file cannot be read.
    """
    patterns: set[GitIgnorePattern] = set()
    try:
        text = gitignore_path.read_text().splitlines()
    except Exception:
        return patterns
    for line in text:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("!"):
            continue
        anchored = line.startswith("/")
        if anchored:
            line = line[1:]
        line = line.rstrip("/")
        if line:
            patterns.add(GitIgnorePattern(pattern=line, anchored=anchored))
    return patterns


def is_binary(path: Path) -> bool:
    """Check whether a file appears to be binary by looking for null bytes.

    Reads up to the first 1024 bytes of the file and checks for `\\x00`.

    Args:
        path: The file path to check.

    Returns:
        True if a null byte is found in the first 1024 bytes, False otherwise.
    """
    try:
        with path.open(mode="rb") as f:
            chunk = f.read(1024)
            return b"\x00" in chunk
    except IOError:
        return False


def split_workspace_paths(paths: Sequence[Path | str]) -> tuple[list[Path], list[Path]]:
    """Split a list of paths into workspace directories and input files.

    Directories are created with `mkdir(parents=True, exist_ok=True)` if
    they do not already exist. Files are returned as-is.

    Args:
        paths: List of filesystem paths.

    Returns:
        A `(directories, files)` tuple where directories are existing or
        newly-created directories, and files are existing regular files.
    """
    dirs: list[Path] = []
    files: list[Path] = []
    for p in paths:
        p = Path(p)
        if p.is_file():
            files.append(p)
        else:
            p.mkdir(parents=True, exist_ok=True)
            dirs.append(p)
    return dirs, files


# Partial string matching to handle different OS/locale error message formats.
# These substrings appear across Linux, macOS, and various container runtimes.
_READONLY_INDICATORS = frozenset(
    {
        "read-only",
        "read only",
        "errno 30",
        "permission denied",
    }
)


def is_readonly_error(message: str) -> bool:
    """Check if an error message indicates a read-only filesystem violation.

    Args:
        message: The error message string to check.

    Returns:
        True if the message contains any read-only related keywords.
    """
    lower = message.lower()
    return any(kw in lower for kw in _READONLY_INDICATORS)


def get_directory_snapshot(
    directory: Path, ignore_patterns: set[str] | None = None
) -> dict[Path, tuple[int, float]]:
    """Take a recursive snapshot of a directory's metadata.

    Walks the directory tree and records the size and mtime of every file,
    skipping directories whose names are in `ignore_patterns`.

    Args:
        directory: The root directory to snapshot.
        ignore_patterns: Set of directory names to skip (e.g.
            `{".git", "__pycache__"}`). If `None`, a default set is used.

    Returns:
        dict mapping relative `Path` objects to `(size_bytes, mtime_float)`
        tuples. Returns an empty dict if the directory does not exist.
    """
    if ignore_patterns is None:
        ignore_patterns = {
            ".git",
            ".venv",
            "__pycache__",
            "node_modules",
            ".pytest_cache",
            ".coverage",
        }

    snapshot: dict[Path, tuple[int, float]] = {}

    if not directory.exists() or not directory.is_dir():
        return snapshot

    # Uses os.scandir (not pathlib.iterdir) for performance: scandir returns
    # stat results without an extra stat() call per entry.
    def _scan(current_dir: Path):
        try:
            for entry in os.scandir(current_dir):
                if entry.name in ignore_patterns:
                    continue
                entry_path = Path(entry.path)
                if entry.is_dir(follow_symlinks=False):
                    _scan(entry_path)
                elif entry.is_file(follow_symlinks=False):
                    try:
                        stat = entry.stat()
                        rel_path = entry_path.relative_to(directory)
                        snapshot[rel_path] = (stat.st_size, stat.st_mtime)
                    except OSError:
                        pass
        except OSError:
            pass

    _scan(directory)
    return snapshot


def get_file_changes(
    before: dict[Path, tuple[int, float]],
    after: dict[Path, tuple[int, float]],
    snapshot_time: datetime.datetime | None = None,
) -> Any:
    """Compare two directory snapshots and return the differences.

    Args:
        before: Snapshot taken before an operation.
        after: Snapshot taken after an operation.
        snapshot_time: Timestamp to record for all detected changes.
            Defaults to the current UTC time.

    Returns:
        A `backyard.types.FileChanges` instance listing added,
        modified, and deleted files with timestamps.
    """
    from backyard.types import FileChange, FileChanges

    if snapshot_time is None:
        snapshot_time = datetime.datetime.now(datetime.timezone.utc)

    added = []
    modified = []
    deleted = []
    all_changes: list[FileChange] = []

    for path, (size, mtime) in after.items():
        if path not in before:
            added.append(path)
            all_changes.append(
                FileChange(path=path, timestamp=snapshot_time, change_type="added")
            )
        else:
            before_size, before_mtime = before[path]
            if size != before_size or mtime != before_mtime:
                modified.append(path)
                all_changes.append(
                    FileChange(
                        path=path, timestamp=snapshot_time, change_type="modified"
                    )
                )

    for path in before:
        if path not in after:
            deleted.append(path)
            all_changes.append(
                FileChange(path=path, timestamp=snapshot_time, change_type="deleted")
            )

    return FileChanges(
        added=sorted(added),
        modified=sorted(modified),
        deleted=sorted(deleted),
        all_changes=sorted(all_changes, key=lambda c: c.timestamp),
    )


class FileChangesTracker:
    """Track file changes in workspace directories across an execution.

    Records a "before" snapshot at construction time and compares it against
    the current state when `compute` is called. Always active when workspace
    directories are configured.

    Attributes:
        workspace_dirs: List of workspace directories being watched.
    """

    def __init__(self, workspace_dirs: list[Path]) -> None:
        """Initialize the tracker and take before-snapshots.

        Args:
            workspace_dirs: Directories to watch for changes.
        """
        self._workspace_dirs = workspace_dirs
        self._snapshots: dict[Path, dict[Path, tuple[int, float]]] = {}
        self._start_time = datetime.datetime.now(datetime.timezone.utc)
        for d in workspace_dirs:
            if d.exists() and d.is_dir():
                self._snapshots[d] = get_directory_snapshot(d)

    @property
    def enabled(self) -> bool:
        """Whether the tracker is actively monitoring directories."""
        return bool(self._workspace_dirs)

    @property
    def has_changes(self) -> bool:
        """Quick check if any changes occurred without building full result."""
        result = self.compute()
        return result.has_changes

    def compute(self) -> Any:
        """Compare current state against before-snapshots.

        Returns:
            A `backyard.types.FileChanges` instance describing files
            added, modified, or deleted since initialization. Returns
            an empty `FileChanges` (no changes) when no workspace dirs
            are configured.
        """
        from backyard.types import FileChange, FileChanges

        if not self.enabled:
            return FileChanges()

        snapshot_time = datetime.datetime.now(datetime.timezone.utc)
        all_added: list[Path] = []
        all_modified: list[Path] = []
        all_deleted: list[Path] = []
        all_changes: list[FileChange] = []
        for d in self._workspace_dirs:
            if d.exists() and d.is_dir():
                after = get_directory_snapshot(d)
                before = self._snapshots.get(d, {})
                changes = get_file_changes(before, after, snapshot_time=snapshot_time)
                all_added.extend(d / p for p in changes.added)
                all_modified.extend(d / p for p in changes.modified)
                all_deleted.extend(d / p for p in changes.deleted)
                if changes.all_changes:
                    all_changes.extend(
                        FileChange(
                            path=d / c.path,
                            timestamp=c.timestamp,
                            change_type=c.change_type,
                        )
                        for c in changes.all_changes
                    )
        return FileChanges(
            added=all_added,
            modified=all_modified,
            deleted=all_deleted,
            all_changes=sorted(all_changes, key=lambda c: c.timestamp),
        )
