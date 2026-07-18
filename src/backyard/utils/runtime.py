"""Container runtime detection and gVisor availability checking.

Provides:
  - Container runtime detection (Podman / Docker)
  - gVisor (runsc) availability checks
"""

from __future__ import annotations

import json
import shutil
import subprocess

from backyard.utils import get_logger

logger = get_logger(__name__)


def detect_container_runtime() -> str:
    """Detect the container runtime (podman or docker) available on the system.

    Attempts to detect podman first, then falls back to docker if podman is not
    available. This ensures podman is prioritized when both are installed.

    Returns:
        Either `"podman"` or `"docker"` depending on what's available.

    Raises:
        RuntimeError: If neither podman nor docker is available.
    """
    if shutil.which("podman"):
        logger.info("Detected container runtime: podman")
        return "podman"

    if shutil.which("docker"):
        logger.info("Detected container runtime: docker")
        return "docker"

    logger.error("Neither podman nor docker found")
    raise RuntimeError(
        "No container runtime found. Install podman or docker to use ContainerSandbox."
    )


def check_gvisor_available(engine: str) -> bool:
    """Check if gVisor (runsc) is registered as a runtime in the container engine.

    Queries the engine's runtime registry rather than checking for the binary
    on PATH, since the engine must have runsc explicitly registered in its
    configuration (e.g. `/etc/docker/daemon.json`) before it can be used.

    Args:
        engine: The container engine name (`"docker"` or `"podman"`).

    Returns:
        True if runsc is registered and available, False otherwise.
    """
    try:
        if engine == "podman":
            cmd = [engine, "info", "--format", "{{json .Host.OCIRuntimes}}"]
        else:
            cmd = [engine, "info", "--format", "{{json .Runtimes}}"]
        result = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if result.returncode != 0:
            return False
        runtimes = json.loads(result.stdout)
        if "runsc" in runtimes:
            logger.info("gVisor (runsc) detected as an available container runtime")
            return True
        logger.warning(
            "gVisor (runsc) is not registered as a container runtime. "
            "For enhanced sandbox isolation, install gVisor and add it to "
            f"your {engine} runtime configuration. "
            "Falling back to default runc."
        )
        return False
    except (json.JSONDecodeError, OSError) as e:
        logger.warning(f"Failed to query {engine} runtimes: {e}")
        return False
