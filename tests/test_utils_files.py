"""Unit tests for backyard.utils.files."""

from __future__ import annotations

import datetime
from pathlib import Path


from backyard.types import FileChange, FileChanges
from backyard.utils.files import (
    FileChangesTracker,
    GitIgnorePattern,
    get_directory_snapshot,
    get_file_changes,
    is_binary,
    is_readonly_error,
    parse_gitignore,
    split_workspace_paths,
)


class TestGitIgnorePattern:
    def test_exact_match(self):
        p = GitIgnorePattern(pattern="__pycache__")
        assert p.matches("__pycache__") is True

    def test_no_match(self):
        p = GitIgnorePattern(pattern="__pycache__")
        assert p.matches("src") is False

    def test_wildcard_match(self):
        p = GitIgnorePattern(pattern="*.pyc")
        assert p.matches("file.pyc") is True
        assert p.matches("file.py") is False

    def test_question_match(self):
        p = GitIgnorePattern(pattern="?.txt")
        assert p.matches("a.txt") is True
        assert p.matches("ab.txt") is False

    def test_anchored_flag(self):
        p = GitIgnorePattern(pattern="build", anchored=True)
        assert p.pattern == "build"
        assert p.anchored is True

    def test_matches_fnmatch_pattern(self):
        p = GitIgnorePattern(pattern="[abc].txt")
        assert p.matches("a.txt") is True
        assert p.matches("d.txt") is False


class TestParseGitignore:
    def test_parse_simple_patterns(self, tmp_path):
        gitignore = tmp_path / ".gitignore"
        gitignore.write_text("__pycache__\n*.pyc\n/build\n")
        patterns = parse_gitignore(gitignore)
        assert GitIgnorePattern(pattern="__pycache__") in patterns
        assert GitIgnorePattern(pattern="*.pyc") in patterns
        assert GitIgnorePattern(pattern="build", anchored=True) in patterns

    def test_skips_comments_and_blanks(self, tmp_path):
        gitignore = tmp_path / ".gitignore"
        gitignore.write_text("# comment\n\n__pycache__\n  \n")
        patterns = parse_gitignore(gitignore)
        assert len(patterns) == 1
        assert GitIgnorePattern(pattern="__pycache__") in patterns

    def test_skips_negation_patterns(self, tmp_path):
        gitignore = tmp_path / ".gitignore"
        gitignore.write_text("*.log\n!important.log\n__pycache__\n")
        patterns = parse_gitignore(gitignore)
        assert GitIgnorePattern(pattern="*.log") in patterns
        assert GitIgnorePattern(pattern="important.log") not in patterns
        assert GitIgnorePattern(pattern="__pycache__") in patterns

    def test_strips_trailing_slash(self, tmp_path):
        gitignore = tmp_path / ".gitignore"
        gitignore.write_text("build/\ndist/\n")
        patterns = parse_gitignore(gitignore)
        assert GitIgnorePattern(pattern="build") in patterns
        assert GitIgnorePattern(pattern="dist") in patterns

    def test_unanchored_patterns_default(self, tmp_path):
        gitignore = tmp_path / ".gitignore"
        gitignore.write_text("__pycache__\n")
        patterns = parse_gitignore(gitignore)
        assert all(p.anchored is False for p in patterns if p.pattern == "__pycache__")

    def test_returns_empty_set_on_read_error(self):
        patterns = parse_gitignore(Path("/nonexistent/.gitignore"))
        assert patterns == set()

    def test_parse_multiline_with_various_syntax(self, tmp_path):
        gitignore = tmp_path / ".gitignore"
        gitignore.write_text(
            "# Dependencies\nnode_modules\n/dist\n*.log\n!access.log\nbuild/\n\n*.tmp\n"
        )
        patterns = parse_gitignore(gitignore)
        expected = {
            GitIgnorePattern(pattern="node_modules"),
            GitIgnorePattern(pattern="dist", anchored=True),
            GitIgnorePattern(pattern="*.log"),
            GitIgnorePattern(pattern="build"),
            GitIgnorePattern(pattern="*.tmp"),
        }
        assert patterns == expected


class TestIsBinary:
    def test_binary_file(self, tmp_path):
        f = tmp_path / "binary.bin"
        f.write_bytes(b"\x00\x01\x02")
        assert is_binary(f) is True

    def test_text_file(self, tmp_path):
        f = tmp_path / "text.txt"
        f.write_text("hello world")
        assert is_binary(f) is False

    def test_empty_file(self, tmp_path):
        f = tmp_path / "empty.txt"
        f.write_text("")
        assert is_binary(f) is False

    def test_binary_with_null_in_first_1024(self, tmp_path):
        f = tmp_path / "mixed.txt"
        f.write_bytes(b"text" + b"\x00" + b"more text")
        assert is_binary(f) is True

    def test_not_a_file(self, tmp_path):
        assert is_binary(tmp_path / "nonexistent.txt") is False

    def test_io_error_returns_false(self, tmp_path):
        broken = tmp_path / "broken"
        broken.write_text("data")
        broken.chmod(0o200)
        assert is_binary(broken) is False


class TestSplitWorkspacePaths:
    def test_splits_dirs_and_files(self, tmp_path):
        d = tmp_path / "dir"
        d.mkdir()
        f = tmp_path / "file.txt"
        f.write_text("data")
        dirs, files = split_workspace_paths([d, f])
        assert dirs == [d]
        assert files == [f]

    def test_creates_directory_if_not_exists(self, tmp_path):
        new_dir = tmp_path / "newdir"
        assert not new_dir.exists()
        dirs, files = split_workspace_paths([new_dir])
        assert dirs == [new_dir]
        assert new_dir.exists()

    def test_empty_list(self):
        dirs, files = split_workspace_paths([])
        assert dirs == []
        assert files == []

    def test_identifies_nonexistent_file_as_directory(self, tmp_path):
        nonexistent_file = tmp_path / "nonexistent.py"
        assert not nonexistent_file.exists()
        dirs, files = split_workspace_paths([nonexistent_file])
        assert len(dirs) == 1
        assert files == []


class TestIsReadonlyError:
    def test_read_only_phrase(self):
        assert is_readonly_error("Read-only file system") is True
        assert is_readonly_error("read only file system") is True

    def test_errno_30(self):
        assert is_readonly_error("errno 30") is True
        assert is_readonly_error("errno 30: Read-only") is True

    def test_permission_denied(self):
        assert is_readonly_error("Permission denied") is True
        assert is_readonly_error("permission denied: /foo") is True

    def test_no_match(self):
        assert is_readonly_error("File not found") is False
        assert is_readonly_error("") is False
        assert is_readonly_error("Disk quota exceeded") is False

    def test_case_insensitive(self):
        assert is_readonly_error("READ-ONLY") is True
        assert is_readonly_error("Read Only") is True
        assert is_readonly_error("PERMISSION DENIED") is True


class TestGetDirectorySnapshot:
    def test_snapshot_single_file(self, tmp_path):
        f = tmp_path / "file.txt"
        f.write_text("hello")
        snapshot = get_directory_snapshot(tmp_path)
        assert Path("file.txt") in snapshot
        size, _ = snapshot[Path("file.txt")]
        assert size == 5

    def test_snapshot_nested(self, tmp_path):
        sub = tmp_path / "subdir"
        sub.mkdir()
        f = sub / "nested.txt"
        f.write_text("content")
        snapshot = get_directory_snapshot(tmp_path)
        assert Path("subdir/nested.txt") in snapshot
        size, _ = snapshot[Path("subdir/nested.txt")]
        assert size == 7

    def test_snapshot_ignores_ignored_dirs(self, tmp_path):
        (tmp_path / "__pycache__").mkdir()
        (tmp_path / "__pycache__" / "cache.pyc").write_text("cached")
        snapshot = get_directory_snapshot(tmp_path)
        assert all("__pycache__" not in str(p) for p in snapshot)

    def test_snapshot_empty_dir(self, tmp_path):
        snapshot = get_directory_snapshot(tmp_path / "nonexistent")
        assert snapshot == {}

    def test_snapshot_only_files(self, tmp_path):
        sub = tmp_path / "subdir"
        sub.mkdir()
        snapshot = get_directory_snapshot(sub)
        assert snapshot == {}

    def test_snapshot_custom_ignore(self, tmp_path):
        (tmp_path / ".cache").mkdir()
        (tmp_path / ".cache" / "cache.dat").write_text("data")
        snapshot = get_directory_snapshot(tmp_path, ignore_patterns={".cache"})
        assert all(".cache" not in str(p) for p in snapshot)

    def test_snapshot_file_size_and_mtime(self, tmp_path):
        f = tmp_path / "data.bin"
        f.write_bytes(b"x" * 100)
        snapshot = get_directory_snapshot(tmp_path)
        size, mtime = snapshot[Path("data.bin")]
        assert size == 100
        assert mtime > 0


class TestGetFileChanges:
    def test_detect_added(self):
        before = {}
        after = {Path("new.txt"): (5, 100.0)}
        changes = get_file_changes(before, after)
        assert changes.added == [Path("new.txt")]
        assert changes.modified == []
        assert changes.deleted == []

    def test_detect_modified(self):
        before = {Path("f.txt"): (5, 100.0)}
        after = {Path("f.txt"): (10, 101.0)}
        changes = get_file_changes(before, after)
        assert changes.modified == [Path("f.txt")]

    def test_detect_deleted(self):
        before = {Path("f.txt"): (5, 100.0)}
        after = {}
        changes = get_file_changes(before, after)
        assert changes.deleted == [Path("f.txt")]

    def test_no_changes(self):
        snap = {Path("f.txt"): (5, 100.0)}
        changes = get_file_changes(snap, snap)
        assert changes.added == []
        assert changes.modified == []
        assert changes.deleted == []

    def test_multiple_changes_together(self):
        before = {
            Path("stay.txt"): (5, 100.0),
            Path("gone.txt"): (3, 100.0),
            Path("old.txt"): (10, 100.0),
        }
        after = {
            Path("stay.txt"): (5, 100.0),
            Path("old.txt"): (15, 110.0),
            Path("new.txt"): (7, 120.0),
        }
        changes = get_file_changes(before, after)
        assert changes.added == [Path("new.txt")]
        assert changes.modified == [Path("old.txt")]
        assert changes.deleted == [Path("gone.txt")]


class TestFileChangesTracker:
    def test_empty_workspace_returns_empty(self):
        tracker = FileChangesTracker([])
        assert tracker.enabled is False
        changes = tracker.compute()
        assert changes is not None
        assert changes.has_changes is False
        assert changes.added == []
        assert changes.modified == []
        assert changes.deleted == []

    def test_tracker_detects_new_file(self, tmp_path):
        tracker = FileChangesTracker([tmp_path])
        (tmp_path / "new.txt").write_text("hello")
        changes = tracker.compute()
        assert changes.has_changes is True
        assert len(changes.added) == 1
        assert changes.added[0] == tmp_path / "new.txt"

    def test_tracker_detects_modification(self, tmp_path):
        f = tmp_path / "f.txt"
        f.write_text("before")
        tracker = FileChangesTracker([tmp_path])
        f.write_text("after")
        changes = tracker.compute()
        assert len(changes.modified) == 1
        assert changes.modified[0] == tmp_path / "f.txt"

    def test_tracker_detects_deletion(self, tmp_path):
        f = tmp_path / "f.txt"
        f.write_text("data")
        tracker = FileChangesTracker([tmp_path])
        f.unlink()
        changes = tracker.compute()
        assert len(changes.deleted) == 1
        assert changes.deleted[0] == tmp_path / "f.txt"

    def test_tracker_no_changes(self, tmp_path):
        (tmp_path / "f.txt").write_text("stable")
        tracker = FileChangesTracker([tmp_path])
        changes = tracker.compute()
        assert changes.has_changes is False
        assert changes.added == []
        assert changes.modified == []
        assert changes.deleted == []

    def test_tracker_has_all_changes_with_timestamps(self, tmp_path):
        tracker = FileChangesTracker([tmp_path])
        (tmp_path / "new.txt").write_text("hello")
        changes = tracker.compute()
        assert len(changes.all_changes) == 1
        assert changes.all_changes[0].change_type == "added"
        assert changes.all_changes[0].path == tmp_path / "new.txt"
        assert changes.all_changes[0].timestamp is not None

    def test_enabled_with_dirs(self, tmp_path):
        tracker = FileChangesTracker([tmp_path])
        assert tracker.enabled is True

    def test_not_enabled_with_no_dirs(self):
        tracker = FileChangesTracker([])
        assert tracker.enabled is False


class TestFileChangesMerge:
    def test_empty_list(self):
        result = FileChanges.merge([])
        assert result.has_changes is False
        assert result.added == []
        assert result.modified == []
        assert result.deleted == []
        assert result.all_changes == []

    def test_single_changes(self):
        now = datetime.datetime.now(datetime.timezone.utc)
        fc = FileChanges(
            added=[Path("a.txt")],
            all_changes=[
                FileChange(path=Path("a.txt"), timestamp=now, change_type="added")
            ],
        )
        result = FileChanges.merge([fc])
        assert result.added == [Path("a.txt")]
        assert result.all_changes == fc.all_changes

    def test_merge_keeps_latest_type(self):
        t1 = datetime.datetime.now(datetime.timezone.utc)
        t2 = t1 + datetime.timedelta(seconds=1)
        fc1 = FileChanges(
            added=[Path("a.txt")],
            all_changes=[
                FileChange(path=Path("a.txt"), timestamp=t1, change_type="added")
            ],
        )
        fc2 = FileChanges(
            modified=[Path("a.txt")],
            all_changes=[
                FileChange(path=Path("a.txt"), timestamp=t2, change_type="modified")
            ],
        )
        result = FileChanges.merge([fc1, fc2])
        assert result.added == []
        assert result.modified == [Path("a.txt")]

    def test_merge_multiple_paths(self):
        t = datetime.datetime.now(datetime.timezone.utc)
        fc1 = FileChanges(
            added=[Path("a.txt")],
            all_changes=[
                FileChange(path=Path("a.txt"), timestamp=t, change_type="added")
            ],
        )
        fc2 = FileChanges(
            modified=[Path("b.txt")],
            all_changes=[
                FileChange(path=Path("b.txt"), timestamp=t, change_type="modified")
            ],
        )
        result = FileChanges.merge([fc1, fc2])
        assert sorted(result.added) == [Path("a.txt")]
        assert sorted(result.modified) == [Path("b.txt")]

    def test_merge_no_all_changes(self):
        fc = FileChanges(added=[Path("a.txt")])
        result = FileChanges.merge([fc])
        assert result.added == [Path("a.txt")]
        assert result.all_changes == []

    def test_merge_with_none_entries_skipped(self):
        t = datetime.datetime.now(datetime.timezone.utc)
        fc = FileChanges(
            added=[Path("a.txt")],
            all_changes=[
                FileChange(path=Path("a.txt"), timestamp=t, change_type="added")
            ],
        )
        result = FileChanges.merge([fc])
        assert result.added == [Path("a.txt")]
