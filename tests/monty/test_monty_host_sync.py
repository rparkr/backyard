"""Test MontySandbox mounts provide live, bidirectional sync with host filesystem."""

from backyard import MontySandbox


class TestMontyHostSync:
    def test_read_file_written_after_mount(self, tmp_path):
        """Files created on the host *after* sandbox init are readable inside."""
        sandbox = MontySandbox(workspace=[tmp_path])

        (tmp_path / "late.txt").write_text("written after sandbox init")

        code = (
            "from pathlib import Path\n"
            f"print(Path('/sandbox/{tmp_path.name}/late.txt').read_text())"
        )
        result = sandbox.run(code)

        assert result.success, f"Execution failed: {result.errors}"
        assert "written after sandbox init" in result.stdout

    def test_write_from_sandbox_appears_on_host(self, tmp_path):
        """Files written through a sandbox mount appear on the host."""
        sandbox = MontySandbox(workspace=[tmp_path])

        code = (
            "from pathlib import Path\n"
            f"Path('/sandbox/{tmp_path.name}/monty_file.txt').write_text('hello from monty')"
        )
        result = sandbox.run(code)

        assert result.success, f"Execution failed: {result.errors}"
        host_file = tmp_path / "monty_file.txt"
        assert host_file.exists(), "File does not exist on host"
        assert host_file.read_text() == "hello from monty"

    def test_bidirectional_sync(self, tmp_path):
        """Read-modify-write cycle: host->sandbox->host."""
        (tmp_path / "shared.txt").write_text("host line\n")

        sandbox = MontySandbox(workspace=[tmp_path])

        code = (
            "from pathlib import Path\n"
            f"p = Path('/sandbox/{tmp_path.name}/shared.txt')\n"
            "content = p.read_text().strip()\n"
            "p.write_text(content + '\\nsandbox line\\n')\n"
            "print(p.read_text().strip())"
        )
        result = sandbox.run(code)

        assert result.success, f"Execution failed: {result.errors}"
        content = tmp_path.joinpath("shared.txt").read_text()
        assert "host line" in content
        assert "sandbox line" in content
