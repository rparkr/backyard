"""Tests for sandbox read-only mode and grant_write_access()."""

from backyard import (
    MontySandbox,
    Sandbox,
    SandboxPermissionError,
    SandboxType,
)


class TestMontySandboxReadonly:
    def test_readonly_blocks_write_to_mount(self, tmp_path):
        """Writing to a mounted directory fails in readonly mode."""
        sandbox = MontySandbox(workspace=[tmp_path], readonly=True)

        code = (
            "from pathlib import Path\n"
            f"Path('/sandbox/{tmp_path.name}/test.txt').write_text('hello')"
        )
        result = sandbox.run(code)

        assert result.failed is True
        assert result.errors is not None
        assert any(isinstance(e, SandboxPermissionError) for e in result.errors)

    def test_readonly_allows_read_from_mount(self, tmp_path):
        """Reading from a mounted directory succeeds in readonly mode."""
        (tmp_path / "existing.txt").write_text("readable content")

        sandbox = MontySandbox(workspace=[tmp_path], readonly=True)

        code = (
            "from pathlib import Path\n"
            f"print(Path('/sandbox/{tmp_path.name}/existing.txt').read_text())"
        )
        result = sandbox.run(code)

        assert result.success is True
        assert "readable content" in result.stdout

    def test_readonly_allows_memory_file_writes(self, tmp_path):
        """Writes to in-memory (non-mounted) paths still work in readonly mode."""
        sandbox = MontySandbox(workspace=[tmp_path], readonly=True)

        code = (
            "from pathlib import Path\n"
            "Path('/scratch.txt').write_text('in-memory ok')\n"
            "print(Path('/scratch.txt').read_text())"
        )
        result = sandbox.run(code)

        assert result.success is True
        assert "in-memory ok" in result.stdout

    def test_grant_write_access_enables_writes(self, tmp_path):
        """After grant_write_access(), writes to mounted directories succeed."""
        sandbox = MontySandbox(workspace=[tmp_path], readonly=True)

        code = (
            "from pathlib import Path\n"
            f"Path('/sandbox/{tmp_path.name}/test.txt').write_text('hello')"
        )
        result = sandbox.run(code)
        assert result.failed is True

        sandbox.grant_write_access()
        assert sandbox.readonly is False

        result = sandbox.run(code)
        assert result.success is True

        host_file = tmp_path / "test.txt"
        assert host_file.exists()
        assert host_file.read_text() == "hello"

    def test_revoke_write_access_reblocks_writes(self, tmp_path):
        """After revoke_write_access(), writes are blocked again."""
        sandbox = MontySandbox(workspace=[tmp_path], readonly=False)
        assert sandbox.readonly is False

        code = (
            "from pathlib import Path\n"
            f"Path('/sandbox/{tmp_path.name}/pre_existing.txt').write_text('before revoke')"
        )
        result = sandbox.run(code)
        assert result.success is True

        sandbox.revoke_write_access()
        assert sandbox.readonly is True

        code2 = (
            "from pathlib import Path\n"
            f"Path('/sandbox/{tmp_path.name}/after_revoke.txt').write_text('should fail')"
        )
        result = sandbox.run(code2)
        assert result.failed is True
        assert any(isinstance(e, SandboxPermissionError) for e in (result.errors or []))

    def test_readonly_param_in_constructor(self, tmp_path):
        """The readonly parameter is accepted in the constructor."""
        sandbox = MontySandbox(workspace=[tmp_path], readonly=True)
        assert sandbox.readonly is True

        sandbox2 = MontySandbox(workspace=[tmp_path], readonly=False)
        assert sandbox2.readonly is False

        sandbox3 = MontySandbox(workspace=[tmp_path])
        assert sandbox3.readonly is False

    def test_readonly_host_file_not_modified(self, tmp_path):
        """Host files are not modified by write attempts in readonly mode."""
        host_file = tmp_path / "important.txt"
        host_file.write_text("original content")

        sandbox = MontySandbox(workspace=[tmp_path], readonly=True)

        code = (
            "from pathlib import Path\n"
            f"Path('/sandbox/{tmp_path.name}/important.txt').write_text('modified by sandbox')"
        )
        result = sandbox.run(code)

        assert result.failed is True
        # Host file must not be modified
        assert host_file.read_text() == "original content"


class TestUnifiedSandboxReadonly:
    def test_unified_sandbox_readonly_param(self, tmp_path):
        """Sandbox accepts and passes through the readonly parameter."""
        sandbox = Sandbox(workspace=[tmp_path], readonly=True)
        try:
            assert sandbox.readonly is True
            assert sandbox.monty is not None
            assert sandbox.monty.readonly is True
        finally:
            sandbox.close()

    def test_unified_sandbox_grant_write_access(self, tmp_path):
        """grant_write_access on unified Sandbox delegates correctly."""
        sandbox = Sandbox(workspace=[tmp_path], readonly=True)
        try:
            assert sandbox.readonly is True

            sandbox.grant_write_access()
            assert sandbox.readonly is False
            if sandbox.monty:
                assert sandbox.monty.readonly is False
        finally:
            sandbox.close()

    def test_unified_sandbox_revoke_write_access(self, tmp_path):
        """revoke_write_access on unified Sandbox delegates correctly."""
        sandbox = Sandbox(workspace=[tmp_path], readonly=False)
        try:
            assert sandbox.readonly is False

            sandbox.revoke_write_access()
            assert sandbox.readonly is True
            if sandbox.monty:
                assert sandbox.monty.readonly is True
        finally:
            sandbox.close()

    def test_readonly_via_sandbox_constructor(self):
        """Sandbox with no workspace handles readonly param gracefully."""
        sandbox = Sandbox(readonly=True)
        try:
            assert sandbox.readonly is True
            result = sandbox.run("1 + 1")
            assert result.success is True
            assert result.result == 2
        finally:
            sandbox.close()

    def test_readonly_sandbox_fallback_to_container_preserves_readonly(self):
        """When upgrading to a container-backed sandbox, the readonly flag is preserved on the container backend."""
        sandbox = Sandbox(readonly=True)
        try:
            code = "unused = 1\ndel unused\nprint('container ok')"
            sandbox.run(code)
            assert sandbox.active_sandbox_type == SandboxType.CONTAINER
            assert sandbox.container is not None
            assert sandbox.container.readonly is True
        finally:
            sandbox.close()

    def test_sandbox_history_preserved_across_grant_revoke(self, tmp_path):
        """History is preserved when toggling write access."""
        sandbox = Sandbox(workspace=[tmp_path], readonly=True)
        try:
            sandbox.run("x = 42")
            sandbox.run("y = 10")
            assert len(sandbox.history) == 2

            sandbox.grant_write_access()
            assert len(sandbox.history) == 2

            sandbox.revoke_write_access()
            assert len(sandbox.history) == 2
        finally:
            sandbox.close()

    def test_sandbox_container_type_with_readonly(self, tmp_path):
        """sandbox_type='container' with readonly=True works together."""
        sandbox = Sandbox(
            workspace=[tmp_path],
            sandbox_type=SandboxType.CONTAINER,
            readonly=True,
        )
        try:
            assert sandbox.active_sandbox_type == SandboxType.CONTAINER
            assert sandbox.readonly is True
            assert sandbox.container is not None
            assert sandbox.container.readonly is True

            result = sandbox.run("1 + 1")
            assert result.success is True
        finally:
            sandbox.close()

    def test_sandbox_readonly_property_setter(self, tmp_path):
        """The readonly property setter works correctly."""
        sandbox = Sandbox(workspace=[tmp_path], readonly=True)
        try:
            assert sandbox.readonly is True
            sandbox.readonly = False
            assert sandbox.readonly is False
            assert sandbox.monty is None or sandbox.monty.readonly is False
            sandbox.readonly = True
            assert sandbox.readonly is True
            assert sandbox.monty is None or sandbox.monty.readonly is True
        finally:
            sandbox.close()

    def test_monty_mode_with_readonly(self):
        """readonly works with sandbox_type='monty'."""
        sandbox = Sandbox(sandbox_type=SandboxType.MONTY, readonly=True)
        try:
            result = sandbox.run("1 + 1")
            assert result.success is True
        finally:
            sandbox.close()
