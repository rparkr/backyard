"""Unit tests for backyard.utils.runtime."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from backyard.utils.runtime import check_gvisor_available, detect_container_runtime


class TestDetectContainerRuntime:
    def test_detects_podman_first(self):
        """Podman is preferred over docker when both are available."""
        with patch("backyard.utils.runtime.shutil.which") as mock_which:
            mock_which.side_effect = lambda x: (
                f"/usr/bin/{x}" if x in ("podman", "docker") else None
            )
            assert detect_container_runtime() == "podman"
            assert mock_which.call_args_list[0][0][0] == "podman"

    def test_falls_back_to_docker(self):
        """Docker is used when podman is not available."""
        with patch("backyard.utils.runtime.shutil.which") as mock_which:
            mock_which.side_effect = lambda x: (
                "/usr/bin/docker" if x == "docker" else None
            )
            assert detect_container_runtime() == "docker"

    def test_raises_when_neither_found(self):
        """RuntimeError is raised when neither podman nor docker is installed."""
        with patch("backyard.utils.runtime.shutil.which", return_value=None):
            with pytest.raises(RuntimeError, match="No container runtime found"):
                detect_container_runtime()

    def test_podman_not_on_path_still_finds_docker(self):
        """Detection works when podman exists but not on PATH."""
        with patch("backyard.utils.runtime.shutil.which") as mock_which:
            mock_which.side_effect = lambda x: (
                "/usr/bin/docker" if x == "docker" else None
            )
            assert detect_container_runtime() == "docker"


class TestCheckGvisorAvailable:
    def test_gvisor_available_podman(self):
        """Returns True when runsc is in podman's runtime list."""
        with patch("subprocess.run") as mock_run:
            mock_result = MagicMock()
            mock_result.returncode = 0
            mock_result.stdout = '{"runsc": {}, "crun": {}}'
            mock_run.return_value = mock_result
            assert check_gvisor_available("podman") is True

    def test_gvisor_available_docker(self):
        """Returns True when runsc is in docker's runtime list."""
        with patch("subprocess.run") as mock_run:
            mock_result = MagicMock()
            mock_result.returncode = 0
            mock_result.stdout = '{"runsc": {}, "runc": {}}'
            mock_run.return_value = mock_result
            assert check_gvisor_available("docker") is True

    def test_gvisor_not_available(self):
        """Returns False when runsc is not in the runtime list."""
        with patch("subprocess.run") as mock_run:
            mock_result = MagicMock()
            mock_result.returncode = 0
            mock_result.stdout = '{"crun": {}}'
            mock_run.return_value = mock_result
            assert check_gvisor_available("podman") is False

    def test_gvisor_check_fails(self):
        """Returns False when the runtime query command fails."""
        with patch("subprocess.run") as mock_run:
            mock_result = MagicMock()
            mock_result.returncode = 1
            mock_result.stdout = ""
            mock_run.return_value = mock_result
            assert check_gvisor_available("podman") is False

    def test_gvisor_bad_json_response(self):
        """Returns False when the runtime query returns invalid JSON."""
        with patch("subprocess.run") as mock_run:
            mock_result = MagicMock()
            mock_result.returncode = 0
            mock_result.stdout = "not valid json"
            mock_run.return_value = mock_result
            assert check_gvisor_available("podman") is False

    def test_gvisor_oserror_handled(self):
        """Returns False when subprocess raises OSError."""
        with patch("subprocess.run", side_effect=OSError("not found")):
            assert check_gvisor_available("podman") is False

    def test_uses_podman_format_for_podman(self):
        """Uses podman-specific JSON format for runtime query."""
        with patch("subprocess.run") as mock_run:
            mock_result = MagicMock()
            mock_result.returncode = 0
            mock_result.stdout = "{}"
            mock_run.return_value = mock_result
            check_gvisor_available("podman")
            cmd = mock_run.call_args[0][0]
            assert cmd[0] == "podman"
            assert "OCIRuntimes" in " ".join(cmd)

    def test_uses_docker_format_for_docker(self):
        """Uses docker-specific JSON format for runtime query."""
        with patch("subprocess.run") as mock_run:
            mock_result = MagicMock()
            mock_result.returncode = 0
            mock_result.stdout = "{}"
            mock_run.return_value = mock_result
            check_gvisor_available("docker")
            cmd = mock_run.call_args[0][0]
            assert cmd[0] == "docker"
            assert "Runtimes" in " ".join(cmd)
