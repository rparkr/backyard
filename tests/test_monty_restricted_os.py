"""Unit tests for RestrictedOSAccess and MontySandbox permission enforcement."""

from __future__ import annotations

from pathlib import PurePosixPath
from unittest.mock import patch

import pytest

from backyard.monty_sandbox import (
    GitIgnorePattern,
    RestrictedOSAccess,
    _collect_ignore_patterns,
    _WRITE_OPS,
)


class TestRestrictedOSAccess:
    def test_readonly_blocks_write_operations(self):
        osa = RestrictedOSAccess(readonly=True)
        for op in _WRITE_OPS:
            with pytest.raises(PermissionError, match="Write access denied"):
                osa.dispatch(op, ("/sandbox/file.txt",))

    def test_readonly_allows_read_operations(self):
        osa = RestrictedOSAccess(readonly=True)
        with patch.object(
            RestrictedOSAccess, "dispatch", return_value="file content"
        ) as mock_super:
            result = osa.dispatch(
                "Path.read_text", (PurePosixPath("/sandbox/file.txt"),)
            )
            assert result == "file content"
            mock_super.assert_called_with(
                "Path.read_text", (PurePosixPath("/sandbox/file.txt"),)
            )

    def test_readwrite_allows_write_operations(self):
        osa = RestrictedOSAccess(readonly=False)
        with patch.object(
            RestrictedOSAccess, "dispatch", return_value=None
        ) as mock_super:
            osa.dispatch("write", ("/sandbox/file.txt",))
            mock_super.assert_called()

    def test_ignored_path_raises_filenotfound(self):
        ignore = frozenset({GitIgnorePattern(pattern="__pycache__")})
        osa = RestrictedOSAccess(readonly=False, ignore_patterns=ignore)
        with pytest.raises(FileNotFoundError, match="hidden path"):
            osa.dispatch("read", (PurePosixPath("/sandbox/__pycache__/cache.py"),))

    def test_non_ignored_path_succeeds(self):
        ignore = frozenset({GitIgnorePattern(pattern="__pycache__")})
        osa = RestrictedOSAccess(readonly=False, ignore_patterns=ignore)
        with patch.object(
            RestrictedOSAccess, "dispatch", return_value=None
        ) as mock_super:
            osa.dispatch("read", (PurePosixPath("/sandbox/src/main.py"),))
            mock_super.assert_called()

    def test_ignored_path_in_kwargs(self):
        ignore = frozenset({GitIgnorePattern(pattern=".git")})
        osa = RestrictedOSAccess(readonly=False, ignore_patterns=ignore)
        with pytest.raises(FileNotFoundError, match="hidden path"):
            osa.dispatch("read", (), {"path": PurePosixPath("/sandbox/.git/config")})

    def test_readonly_takes_precedence_over_ignore(self):
        ignore = frozenset({GitIgnorePattern(pattern="__pycache__")})
        osa = RestrictedOSAccess(readonly=True, ignore_patterns=ignore)
        with pytest.raises(PermissionError, match="Write access denied"):
            osa.dispatch("write", (PurePosixPath("/sandbox/__pycache__/cache.py"),))

    def test_dispatch_ignored_write_raises_permission_first(self):
        ignore = frozenset({GitIgnorePattern(pattern="__pycache__")})
        osa = RestrictedOSAccess(readonly=True, ignore_patterns=ignore)
        with pytest.raises(PermissionError, match="Write access denied"):
            osa.dispatch("write", (PurePosixPath("/sandbox/__pycache__/cache.py"),))

    def test_str_path_checked_for_ignore(self):
        ignore = frozenset({GitIgnorePattern(pattern=".venv")})
        osa = RestrictedOSAccess(readonly=False, ignore_patterns=ignore)
        with pytest.raises(FileNotFoundError, match="hidden path"):
            osa.dispatch("read", ("/sandbox/.venv/bin/python",))

    def test_wildcard_ignore_pattern(self):
        ignore = frozenset({GitIgnorePattern(pattern="*.pyc")})
        osa = RestrictedOSAccess(readonly=False, ignore_patterns=ignore)
        with pytest.raises(FileNotFoundError):
            osa.dispatch("read", (PurePosixPath("/sandbox/src/module.pyc"),))

    def test_non_matching_wildcard_succeeds(self):
        ignore = frozenset({GitIgnorePattern(pattern="*.pyc")})
        osa = RestrictedOSAccess(readonly=False, ignore_patterns=ignore)
        with patch.object(
            RestrictedOSAccess, "dispatch", return_value=None
        ) as mock_super:
            osa.dispatch("read", (PurePosixPath("/sandbox/src/module.py"),))
            mock_super.assert_called()

    def test_empty_path_returns_root(self):
        """`''`/`'.'` have no path parts; the override returns the FS root."""
        import pydantic_monty

        osa = RestrictedOSAccess(
            files=[pydantic_monty.MemoryFile("a.txt", "hi")], root_dir="/sandbox"
        )
        assert osa._get_entry(PurePosixPath("")) is not None
        assert osa._get_entry(PurePosixPath(".")) is not None
        assert osa._get_entry(PurePosixPath("/sandbox/a.txt")) is not None
        assert osa._get_entry(PurePosixPath("/missing")) is None

    def test_anchored_pattern_only_matches_root(self):
        ignore = frozenset({GitIgnorePattern(pattern="build", anchored=True)})
        osa = RestrictedOSAccess(readonly=False, ignore_patterns=ignore)
        with pytest.raises(FileNotFoundError):
            osa.dispatch(
                "Path.read_text", (PurePosixPath("/sandbox/build/output.log"),)
            )
        with patch.object(
            RestrictedOSAccess, "dispatch", return_value=None
        ) as mock_super:
            osa.dispatch(
                "Path.read_text", (PurePosixPath("/sandbox/src/build/cache.dat"),)
            )
            mock_super.assert_called()


class TestCollectIgnorePatterns:
    def test_includes_always_ignored(self, tmp_path):
        result = _collect_ignore_patterns([tmp_path])
        patterns = {p.pattern for p in result}
        assert ".git" in patterns
        assert ".venv" in patterns
        assert "__pycache__" in patterns

    def test_includes_gitignore_patterns(self, tmp_path):
        (tmp_path / ".gitignore").write_text("*.log\n/build\n")
        result = _collect_ignore_patterns([tmp_path])
        patterns = {p.pattern for p in result}
        assert "*.log" in patterns

    def test_handles_missing_gitignore(self, tmp_path):
        result = _collect_ignore_patterns([tmp_path])
        assert len(result) >= 4

    def test_handles_empty_workspace(self):
        result = _collect_ignore_patterns([])
        assert len(result) >= 4


class TestMontySandboxPermissionIntegration:
    def test_grant_write_access_flips_flag(self):
        from backyard import MontySandbox

        sb = MontySandbox(readonly=True)
        assert sb.readonly is True
        sb.grant_write_access()
        assert sb.readonly is False

    def test_revoke_write_access_flips_flag(self):
        from backyard import MontySandbox

        sb = MontySandbox(readonly=False)
        assert sb.readonly is False
        sb.revoke_write_access()
        assert sb.readonly is True

    def test_readonly_property_setter(self):
        from backyard import MontySandbox

        sb = MontySandbox()
        sb.readonly = True
        assert sb.readonly is True
        sb.readonly = False
        assert sb.readonly is False

    def test_run_in_readonly_mode(self):
        from backyard import MontySandbox

        sb = MontySandbox(readonly=True)
        result = sb.run("1 + 1")
        assert result.success is True
        assert result.result == 2
