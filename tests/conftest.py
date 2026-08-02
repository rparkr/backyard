"""Shared fixtures and mocks for backyard tests."""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "network: marks tests that require network access (skipped when offline)",
    )


@pytest.fixture(autouse=True)
def _container_writable_tmp_path(tmp_path: Path) -> None:
    """Make pytest temp dirs accessible to the sandbox container user.

    Container integration tests mount `tmp_path` workspaces into containers
    that run as a non-root image user (UID 1000) with no host UID mapping on
    Docker and keep-id mapping on Podman. pytest creates temp dirs owned by
    the host user with mode 0700, so the container user can neither traverse
    nor write them when the host UID differs (e.g. CI runner UID 1001).
    Loosening the modes keeps the container tests engine- and UID-agnostic.
    """
    for path in (tmp_path, *tmp_path.parents):
        if path != tmp_path and not path.name.startswith("pytest-"):
            break
        try:
            path.chmod(0o777)
        except OSError:
            break


@pytest.fixture
def mock_container_runtime_docker():
    """Mock container runtime detection to return 'docker'."""
    with patch("backyard.utils.runtime.shutil.which") as mock_which:
        mock_which.side_effect = lambda x: f"/usr/bin/{x}" if x == "docker" else None
        with patch("backyard.container_sandbox.check_gvisor_available") as mock_gvisor:
            mock_gvisor.return_value = False
            yield


@pytest.fixture
def mock_container_runtime_podman():
    """Mock container runtime detection to return 'podman'."""
    with patch("backyard.utils.runtime.shutil.which") as mock_which:
        mock_which.side_effect = lambda x: (
            f"/usr/bin/{x}" if x in ("podman", "docker") else None
        )
        with patch("backyard.container_sandbox.check_gvisor_available") as mock_gvisor:
            mock_gvisor.return_value = False
            yield


@pytest.fixture
def mock_subprocess_run():
    """Mock subprocess.run to return a successful result."""
    with patch("subprocess.run") as mock_run:
        mock_result = MagicMock(spec=subprocess.CompletedProcess)
        mock_result.returncode = 0
        mock_result.stdout = ""
        mock_result.stderr = ""
        mock_run.return_value = mock_result
        yield mock_run


@pytest.fixture
def mock_subprocess_run_failure():
    """Mock subprocess.run to return a failure result."""
    with patch("subprocess.run") as mock_run:
        mock_result = MagicMock(spec=subprocess.CompletedProcess)
        mock_result.returncode = 1
        mock_result.stdout = ""
        mock_result.stderr = "error"
        mock_run.return_value = mock_result
        yield mock_run


@pytest.fixture
def mock_create_subprocess():
    """Mock asyncio.create_subprocess_exec for container operations.

    Returns a mock process with configurable stdout/stderr and returncode.
    """
    with patch("asyncio.create_subprocess_exec") as mock_create:
        mock_proc = AsyncMock()
        mock_proc.communicate = AsyncMock(return_value=(b"container-id-123\n", b""))
        mock_proc.returncode = 0
        mock_proc.stdin = AsyncMock()
        mock_proc.stdout = AsyncMock()
        mock_proc.stdout.readline = AsyncMock()
        mock_create.return_value = mock_proc
        yield mock_create, mock_proc


@pytest.fixture
def mock_relay_exchange():
    """Mock the _relay_exchange method to return a successful response."""
    with patch(
        "backyard.container_sandbox.ContainerSandbox._relay_exchange",
        new_callable=AsyncMock,
    ) as mock_exchange:
        mock_exchange.return_value = {"success": True, "stdout": "42", "result": 42}
        yield mock_exchange


@pytest.fixture
def tmp_workspace(tmp_path: Path) -> Path:
    """Create a temporary workspace directory with some initial files."""
    ws = tmp_path / "workspace"
    ws.mkdir(parents=True, exist_ok=True)
    return ws
