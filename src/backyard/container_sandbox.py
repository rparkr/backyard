"""Container-based Python sandbox using Podman or Docker.

`ContainerSandbox` provides full Python feature support by running
Python inside a container that persists across calls. It manages the full container
lifecycle: image building, container start/stop, package installation via `uv`,
and a persistent daemon for stateful execution.

Architecture
------------
The sandbox communicates with a Python daemon inside the container via stdin/stdout
through a relay script. The relay bridges `docker exec` I/O to a Unix socket
that the daemon listens on, avoiding the need for TCP or HTTP inside the container.

Key features:
  - Full network isolation (`--network none`)
  - Memory and CPU limits via cgroups
  - Optional gVisor runtime for enhanced sandbox isolation
  - PyPI package installation via `uv`
  - Stateful execution across calls via a persistent daemon
  - File change tracking across workspace directories
"""

from __future__ import annotations

import asyncio
import ast
import atexit
import datetime
import hashlib
import inspect
import json
import subprocess
import uuid
from asyncio import subprocess as async_subprocess
from importlib.resources import as_file, files
from pathlib import Path
from typing import Any
from typing_extensions import Self

from backyard.errors import (
    SandboxError,
    SandboxMemoryError,
    SandboxPermissionError,
    SandboxRuntimeError,
    SandboxTimeoutError,
)
from backyard.types import (
    InstallResult,
    RichOutput,
    SandboxConfig,
    SandboxExecution,
    SandboxInput,
)
from backyard.utils import (
    FileChangesTracker,
    check_gvisor_available,
    detect_container_runtime,
    detect_dependencies,
    get_logger,
    is_readonly_error,
    load_module_mapping,
    run_sync,
    split_workspace_paths,
)

logger = get_logger(__name__)

_CONTAINER_SANDBOX_PARAMS = frozenset(
    {
        "max_duration_sec",
        "max_memory_mb",
        "dependencies",
    }
)

_DAEMON_READY_TIMEOUT_SEC = 10
_DAEMON_PING_TIMEOUT_SEC = 3
_RELAY_EXCHANGE_DEFAULT_TIMEOUT_SEC = 10
_ADMIN_REQUEST_TIMEOUT_SEC = 5
_SEND_REQUEST_DEFAULT_TIMEOUT_SEC = 120
_SEND_REQUEST_WITH_RESTART_TIMEOUT_SEC = 10
_PING_TIMEOUT_SEC = 5


class ContainerSandbox:
    """Container-based sandbox using Podman or Docker with a persistent daemon.

    Manages the full lifecycle of a sandboxed Python environment inside a
    container, including image building, container start/stop, package
    management, and stateful code execution via a relay-daemon architecture.

    Attributes:
        IMAGE_NAME: Default container image name.
        config: The `SandboxConfig` used to initialize this sandbox.
        container_runtime: Detected container engine (`"podman"` or `"docker"`).
        container_id: The running container's ID, or `None` if not started.
        container_name: The running container's name, or `None`.
        installed_packages: Set of PyPI package names installed in the container.
        workspace_dirs: Directories mounted into the container.
        input_files: Individual files mounted into the container.
        track_file_changes: Whether file change tracking is enabled.
    """

    IMAGE_NAME: str = "backyard-sandbox"

    def __init__(
        self,
        max_duration_sec: float = 10.0,
        max_memory_mb: int | None = 128,
        max_cpus: float | None = 1.0,
        enable_network: bool | None = False,
        enable_package_cache: bool | None = False,
        image_name: str | None = None,
        workspace: list[Path | str] | None = None,
        readonly: bool = False,
        tmpfs_size_mb: int = 16,
        max_output_bytes: int = 10 * 1024 * 1024,
    ) -> None:
        """Initialize a container-based sandbox.

        Performs runtime detection (podman vs docker, gVisor availability)
        but does not start the container until the first `run` call.

        Args:
            max_duration_sec: Maximum execution time per call in seconds.
                Defaults to 10.0.
            max_memory_mb: Container memory limit in MB. Defaults to 128.
            max_cpus: Container CPU limit. Defaults to 1.0.
            enable_network: Enable network access in the container.
            enable_package_cache: Cache PyPI packages on the host via a
                container volume.
            image_name: Container image name. Defaults to `backyard-sandbox`.
            workspace: Directories and files to mount into the container.
            readonly: Start with read-only mounts.
            tmpfs_size_mb: Size in MB of the in-memory tmpfs for `/tmp`.
                Defaults to 16. Set to 0 to disable.
            max_output_bytes: Maximum bytes for serialized output before truncation.
                Defaults to 10 MiB.

        Example:
            >>> sb = ContainerSandbox(max_memory_mb=256)
            >>> result = sb.run("print('hello from the Container sandbox')")
        """
        self.config = SandboxConfig(
            max_duration_sec=max_duration_sec,
            max_memory_mb=max_memory_mb,
            max_cpus=max_cpus,
            enable_network=enable_network,
            enable_package_cache=enable_package_cache,
            tmpfs_size_mb=tmpfs_size_mb,
            image_name=image_name or self.IMAGE_NAME,
            workspace=workspace,
        )

        self.dockerfile_path = files("backyard").joinpath("container", "Dockerfile")
        self._image_ready = False
        self._source_hash: str | None = None
        self._module_mapping = None

        self.container_runtime = detect_container_runtime()
        self._gvisor_available = check_gvisor_available(self.container_runtime)
        self.container_id: str | None = None
        self.container_name: str | None = None
        self._relay_proc: async_subprocess.Process | None = None
        self.installed_packages: set[str] = set()
        self._readonly = readonly
        self.max_output_bytes = max_output_bytes

        dirs, input_files = split_workspace_paths(workspace or [])
        self.workspace_dirs: list[Path] = dirs
        self.input_files: list[Path] = input_files

        atexit.register(self._cleanup_at_exit)

    @property
    def workspace(self) -> list[Path]:
        """Directories and files mounted into the container."""
        return self.workspace_dirs + self.input_files

    @workspace.setter
    def workspace(self, paths: list[Path]) -> None:
        dirs, input_files = split_workspace_paths(paths)
        self.workspace_dirs = dirs
        self.input_files = input_files
        if self.container_id is not None:
            logger.warning(
                "Changing workspace after container start won't affect existing container mounts. "
                "New workspace directories will only apply to file-change tracking."
            )

    def _cleanup_at_exit(self) -> None:
        """Clean up the container at process exit (registered via `atexit`)."""
        try:
            self.close()
        except Exception:
            pass

    @property
    def max_duration_sec(self) -> int | float | None:
        """Maximum execution time per call in seconds."""
        return self.config.max_duration_sec

    @max_duration_sec.setter
    def max_duration_sec(self, value: int | float | None) -> None:
        self.config.max_duration_sec = value

    @property
    def max_memory_mb(self) -> int | None:
        """Container memory limit in MB."""
        return self.config.max_memory_mb

    @max_memory_mb.setter
    def max_memory_mb(self, value: int | None) -> None:
        self.config.max_memory_mb = value
        if self.container_id:
            try:
                self.update_resource_limits(memory_mb=value)
            except Exception:
                logger.warning("Failed to apply memory limit update", exc_info=True)

    @property
    def max_cpus(self) -> float | None:
        """Container CPU limit."""
        return self.config.max_cpus

    @max_cpus.setter
    def max_cpus(self, value: float | None) -> None:
        self.config.max_cpus = value
        if self.container_id:
            try:
                self.update_resource_limits(cpus=value)
            except Exception:
                logger.warning("Failed to apply CPU limit update", exc_info=True)

    @property
    def enable_network(self) -> bool | None:
        """Whether network access is enabled in the container."""
        return self.config.enable_network

    @enable_network.setter
    def enable_network(self, value: bool | None) -> None:
        self.config.enable_network = value

    @property
    def enable_package_cache(self) -> bool | None:
        """Whether PyPI package caching is enabled."""
        return self.config.enable_package_cache

    @enable_package_cache.setter
    def enable_package_cache(self, value: bool | None) -> None:
        self.config.enable_package_cache = value

    @property
    def image_name(self) -> str:
        """Container image name."""
        return self.config.image_name or self.IMAGE_NAME

    @image_name.setter
    def image_name(self, value: str) -> None:
        self.config.image_name = value

    @property
    def readonly(self) -> bool:
        """Whether mounts are in read-only mode."""
        return self._readonly

    @readonly.setter
    def readonly(self, value: bool) -> None:
        if value == self._readonly:
            return
        self._readonly = value

    def grant_write_access(self) -> None:
        """Switch to read-write mode, restarting the container if needed.

        If the container is already running, it is restarted with read-write
        mounts and execution history is replayed to restore session state.
        """
        if not self._readonly:
            return
        self._readonly = False
        if self.container_id is not None:
            self._restart_container_sync()

    def revoke_write_access(self) -> None:
        """Switch to read-only mode, restarting the container if needed.

        If the container is already running, it is restarted with read-only
        mounts and execution history is replayed to restore session state.
        """
        if self._readonly:
            return
        self._readonly = True
        if self.container_id is not None:
            self._restart_container_sync()

    def _restart_container_sync(self) -> None:
        """Synchronous wrapper around `_restart_container`."""
        run_sync(self._restart_container())

    async def grant_write_access_async(self) -> None:
        """Async version of `grant_write_access`."""
        if not self._readonly:
            return
        self._readonly = False
        if self.container_id is not None:
            await self._restart_container()

    async def revoke_write_access_async(self) -> None:
        """Async version of `revoke_write_access`."""
        if self._readonly:
            return
        self._readonly = True
        if self.container_id is not None:
            await self._restart_container()

    async def _restart_container(self) -> None:
        """Restart the container with updated mount settings.

        Stops the current container, starts a fresh one, and re-installs
        any previously installed packages.
        """
        if not self.container_id:
            return
        saved_packages = set(self.installed_packages)
        self._cleanup_container()
        self.installed_packages.clear()
        await self._start_container()
        if saved_packages:
            success, output = await self._install_packages(list(saved_packages))
            if success:
                self.installed_packages.update(saved_packages)

    def __repr__(self) -> str:
        return (
            f"ContainerSandbox("
            f"max_duration_sec={self.max_duration_sec!r}, "
            f"max_memory_mb={self.max_memory_mb!r}, "
            f"max_cpus={self.max_cpus!r}, "
            f"enable_network={self.enable_network!r}, "
            f"enable_package_cache={self.enable_package_cache!r}, "
            f"image_name={self.image_name!r}"
            ")"
        )

    @property
    def module_mapping(self) -> dict[str, str]:
        """Module-to-PyPI package name mapping, loaded on first access."""
        if self._module_mapping is None:
            self._module_mapping = load_module_mapping()
        return self._module_mapping

    # ── Image management ──────────────────────────────────────────────────────

    async def _ensure_image(self) -> None:
        """Ensure the container image exists and is up to date.

        Checks if the image is already available via `images --quiet`.
        If the image exists, compares the source-hash label stored on the
        image against the current contents of every file bundled into the
        image (`Dockerfile`, `daemon.py`, `relay.py`). Rebuilds if they
        differ. If the image doesn't exist, builds it from the project's
        `Dockerfile`.

        Raises:
            RuntimeError: If the image build fails.
        """
        source_hash = self._get_image_source_hash()

        if self._image_ready and self._source_hash == source_hash:
            return

        # Check if the image exists and has a matching source label
        proc = await asyncio.create_subprocess_exec(
            self.container_runtime,
            "images",
            "--quiet",
            self.image_name,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await proc.communicate()
        image_id = stdout.decode().strip()

        if image_id:
            stored_hash = await self._get_image_label("backyard.source_sha256")
            if stored_hash == source_hash:
                self._image_ready = True
                self._source_hash = source_hash
                return
            if stored_hash:
                logger.info(
                    f"Sandbox source files changed, rebuilding image {self.image_name}..."
                )

        logger.info(f"Building container image {self.image_name}...")
        with as_file(self.dockerfile_path) as df_path:
            proc = await asyncio.create_subprocess_exec(
                self.container_runtime,
                "build",
                "--tag",
                self.image_name,
                "--file",
                str(df_path),
                "--label",
                f"backyard.source_sha256={source_hash}",
                str(df_path.parent),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            _, stderr = await proc.communicate()
            if proc.returncode != 0:
                raise RuntimeError(
                    f"Failed to build image {self.image_name}: "
                    f"{stderr.decode().strip()}"
                )
        self._image_ready = True
        self._source_hash = source_hash

    def _get_image_source_hash(self) -> str:
        """Compute SHA256 hex digest of all files bundled into the image.

        Includes the `Dockerfile`, `daemon.py`, and `relay.py` so that
        changes to any of them trigger a rebuild of the container image.

        Returns:
            SHA256 hex digest of the concatenated file contents.
        """
        hasher = hashlib.sha256()
        with as_file(self.dockerfile_path) as df_path:
            container_dir = df_path.parent
            for file_name in ("Dockerfile", "daemon.py", "relay.py"):
                hasher.update((container_dir / file_name).read_bytes())
        return hasher.hexdigest()

    async def _get_image_label(self, key: str) -> str | None:
        """Read a label from the built image metadata."""
        proc = await asyncio.create_subprocess_exec(
            self.container_runtime,
            "inspect",
            "--format",
            f'{{{{index .Config.Labels "{key}"}}}}',
            self.image_name,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await proc.communicate()
        val = stdout.decode().strip()
        return val if val and val != "<nil>" else None

    # ── Mount helpers ────────────────────────────────────────────────────────

    def _build_mount_args(self) -> tuple[list[str], str]:
        """Build container mount arguments and determine the working directory.

        Constructs `--volume` arguments for workspace
        directories and input files. The working directory is set to the
        first workspace directory, or `/sandbox` if none are specified.

        Returns:
            A `(mount_args_list, workdir)` tuple.
        """
        cmd: list[str] = []
        workdir = "/sandbox"
        # 'z' is a SELinux label flag required by podman/docker so the
        # container process can read/write the bind-mounted directory.
        # 'ro' vs 'rw' controls whether writes to the mount are permitted.
        # We use lowercase 'z' (shared label) rather than uppercase 'Z' (private
        # label) because 'Z' triggers an expensive recursive SELinux relabeling of
        # every file in the workspace — a ~5s kernel operation per 20k files —
        # while 'z' reuses the existing container_file_t label when present.
        # Workspace directories contain the user's own source code, so shared
        # labeling is the correct isolation model.
        # It is common to have 20k files or more due to `.venv` directories, so we
        # avoid relabeling them.
        mount_mode = "ro,z" if self._readonly else "rw,z"

        if self.workspace_dirs:
            for d in self.workspace_dirs:
                if d.exists() and d.is_dir():
                    mount_path = f"/sandbox/{d.name}"
                    cmd.extend(
                        [
                            "--volume",
                            f"{d.absolute()}:{mount_path}:{mount_mode}",
                        ]
                    )
            # Assume that the first directory added to the workspace is the primary
            # workspace directory.
            workdir = f"/sandbox/{self.workspace_dirs[0].name}"

        if self.input_files:
            for f in self.input_files:
                if f.exists() and f.is_file():
                    cmd.extend(
                        [
                            "--volume",
                            f"{f.absolute()}:/sandbox/{f.name}:{mount_mode}",
                        ]
                    )

        return cmd, workdir

    # ── Container lifecycle (async only) ──────────────────────────────────────

    async def _start_container(self) -> None:
        """Start the container and the relay process.

        Builds the image if needed, creates a named container, starts it
        with the configured resource limits and mounts, then spawns the
        relay process that bridges stdin/stdout to the daemon's Unix socket.

        Raises:
            RuntimeError: If the container fails to start or the daemon
                does not become ready within the timeout period.
        """
        if self.container_id:
            return

        await self._ensure_image()

        self.container_name = f"backyard-sandbox-{uuid.uuid4().hex[:12]}"

        memory = self.config.max_memory_mb
        cpus = self.config.max_cpus

        cmd = [
            self.container_runtime,
            "run",
            "--detach",
            "--name",
            self.container_name,
        ]
        # Podman rootless uses user namespaces that map container UIDs to
        # subordinate UIDs by default. This means the non-root `sandbox` user
        # (UID 1000) inside the container cannot write to host-mounted volumes
        # owned by the host user. --userns=keep-id maps the container user's
        # UID to the host user's UID so that file permissions on bind mounts
        # work correctly without running the container as root.
        if self.container_runtime == "podman":
            cmd.append("--userns=keep-id")
        if self._gvisor_available:
            cmd.extend(["--runtime", "runsc"])
        if not self.config.enable_network:
            cmd.extend(["--network", "none"])
        if memory:
            cmd.extend(["--memory", f"{memory}m"])
        if cpus:
            cmd.extend(["--cpus", str(cpus)])
        if self.config.enable_package_cache:
            cmd.extend(
                [
                    "--volume",
                    "backyard-sandbox-uv-cache:/home/sandbox/.cache/uv:z",
                ]
            )

        # In-memory tmpfs for scratch files — bounded, noexec, ephemeral on exit.
        # TMPDIR is set so Python's tempfile / uv / pip etc. use it automatically.
        tmpfs_mb = self.config.tmpfs_size_mb
        if tmpfs_mb:
            cmd.extend(
                [
                    "--tmpfs",
                    f"/tmp:size={tmpfs_mb}m,noexec,nosuid",
                ]
            )

        mount_args, workdir = self._build_mount_args()
        cmd.extend(mount_args)
        cmd.extend(["--workdir", workdir])
        cmd.append(self.image_name)

        logger.info(f"Starting persistent container {self.container_name}...")
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await proc.communicate()
        if proc.returncode != 0:
            raise RuntimeError(f"Failed to start container: {stdout.decode()}")
        self.container_id = stdout.decode().strip()

        self._relay_proc = await asyncio.create_subprocess_exec(
            self.container_runtime,
            "exec",
            "-i",
            self.container_id,
            "python3",
            "/sandbox/relay.py",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        try:
            await self._wait_for_daemon()
        except RuntimeError:
            self._cleanup_container()
            raise

    async def _wait_for_daemon(self) -> None:
        """Poll the daemon with ping requests until it becomes responsive.

        Raises:
            RuntimeError: If the daemon does not respond within the timeout period.
        """
        deadline = asyncio.get_running_loop().time() + _DAEMON_READY_TIMEOUT_SEC
        while asyncio.get_running_loop().time() < deadline:
            try:
                resp = await self._relay_exchange(
                    {"type": "ping"}, timeout=_DAEMON_PING_TIMEOUT_SEC
                )
                if resp.get("success"):
                    return
            except Exception:
                pass
        raise RuntimeError(
            f"Daemon did not become ready within {_DAEMON_READY_TIMEOUT_SEC} seconds"
        )

    def _cleanup_container(self) -> None:
        """Synchronously stop and remove the container and relay process."""
        logger.info(f"Cleaning up container {self.container_name}...")
        if self._relay_proc:
            try:
                self._relay_proc.kill()
            except Exception:
                pass
            self._relay_proc = None
        if self.container_id:
            subprocess.run(
                [self.container_runtime, "stop", "--time", "0", self.container_id],
                capture_output=True,
                check=False,
            )
            subprocess.run(
                [self.container_runtime, "rm", self.container_id],
                capture_output=True,
                check=False,
            )
        self.container_id = None
        self.container_name = None
        self.installed_packages.clear()

    # ── Relay I/O ────────────────────────────────────────────────────────────

    async def _relay_exchange(
        self,
        payload: dict[str, Any],
        timeout: float = _RELAY_EXCHANGE_DEFAULT_TIMEOUT_SEC,
    ) -> dict[str, Any]:
        """Send a JSON payload to the relay and return the response.

        Writes a JSON line to the relay's stdin and reads one JSON line
        from its stdout.

        Args:
            payload: The JSON-serializable request dict.
            timeout: Maximum seconds to wait for a response.

        Returns:
            The JSON response dict from the daemon.

        Raises:
            subprocess.TimeoutExpired: If the response is not received
                within `timeout` seconds.
            BrokenPipeError: If the relay process closes stdout.
        """
        assert self._relay_proc is not None
        assert self._relay_proc.stdin is not None
        assert self._relay_proc.stdout is not None

        line = (json.dumps(payload) + "\n").encode("utf-8")
        self._relay_proc.stdin.write(line)
        await self._relay_proc.stdin.drain()

        try:
            response_line = await asyncio.wait_for(
                self._relay_proc.stdout.readline(),
                timeout=timeout,
            )
        except asyncio.TimeoutError:
            raise subprocess.TimeoutExpired([self.container_runtime, "exec"], timeout)

        if not response_line:
            raise BrokenPipeError("Relay process closed stdout")
        return json.loads(response_line.decode("utf-8"))

    async def _send_request(
        self,
        payload: dict[str, Any],
        timeout: float = _SEND_REQUEST_DEFAULT_TIMEOUT_SEC,
    ) -> dict[str, Any]:
        """Send a request to the daemon and return the response.

        Handles timeouts, JSON decode errors, and connection errors
        gracefully, returning an error dict instead of raising.

        Args:
            payload: The request dict to send.
            timeout: Maximum seconds to wait for a response.

        Returns:
            A response dict with at minimum a `"success"` key.
        """
        assert self._relay_proc is not None, "Container not started"
        assert self.container_id is not None, "Container not started"
        try:
            return await self._relay_exchange(payload, timeout)
        except subprocess.TimeoutExpired:
            return {"success": False, "error": "Request timed out"}
        except json.JSONDecodeError:
            return {"success": False, "error": "Invalid response from daemon"}
        except (BrokenPipeError, OSError) as e:
            return {"success": False, "error": f"Relay connection lost: {e}"}

    async def _send_request_with_restart(
        self,
        payload: dict[str, Any],
        timeout: float = _SEND_REQUEST_WITH_RESTART_TIMEOUT_SEC,
    ) -> dict[str, Any]:
        """Send a request with relay restart on timeout, OOM detection.

        Unlike `_send_request`, this method restarts the relay process
        on timeout and checks if the container was OOM-killed on connection
        errors.

        This is used for code execution requests, which can hang due to
        OOM or CPU exhaustion. Administrative requests (e.g. package
        install, reset) use the simpler _send_request instead, since
        they don't risk OOM-kill and don't need relay restart logic.

        Args:
            payload: The request dict to send.
            timeout: Maximum seconds to wait for a response.

        Returns:
            A response dict with at minimum a `"success"` key.

        Raises:
            MemoryError: If the container was OOM-killed.
        """
        assert self._relay_proc is not None, "Container not started"
        assert self.container_id is not None, "Container not started"
        try:
            return await self._relay_exchange(payload, timeout)
        except subprocess.TimeoutExpired:
            await self._restart_relay()
            raise
        except (BrokenPipeError, OSError):
            if await self._was_container_oom_killed():
                raise MemoryError("Container was OOM-killed")
            raise

    async def _restart_relay(self) -> None:
        """Restart the relay process without recreating the container."""
        if self._relay_proc:
            try:
                self._relay_proc.kill()
                await self._relay_proc.wait()
            except Exception:
                pass
        if self.container_id:
            self._relay_proc = await asyncio.create_subprocess_exec(
                self.container_runtime,
                "exec",
                "-i",
                self.container_id,
                "python3",
                "/sandbox/relay.py",
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )

    async def _was_container_oom_killed(self) -> bool:
        """Check if the container was killed by the OOM killer.

        Checks the engine's `State.OOMKilled` flag first, then falls back to
        reading the cgroup v2 `oom_kill` counter from inside the container.
        The fallback covers engines (e.g. Podman < 5) that do not set
        `State.OOMKilled` when an exec'd process such as the relay is killed,
        even though the kill is charged to the container's cgroup.

        Returns:
            True if the container was OOM-killed.
        """
        if not self.container_id:
            return False
        if await self._container_state_oom_killed(self.container_id):
            return True
        return await self._container_cgroup_oom_killed(self.container_id)

    async def _container_state_oom_killed(self, container_id: str) -> bool:
        """Read the engine's `State.OOMKilled` flag for the container.

        Args:
            container_id: The container to inspect.

        Returns:
            True if the flag is set to `"true"`.
        """
        proc = await asyncio.create_subprocess_exec(
            self.container_runtime,
            "inspect",
            container_id,
            "--format",
            "{{.State.OOMKilled}}",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await proc.communicate()
        return stdout.decode().strip() == "true"

    async def _container_cgroup_oom_killed(self, container_id: str) -> bool:
        """Read the cgroup v2 `oom_kill` counter from inside the container.

        The relay process runs in the container's cgroup, so an OOM kill of
        the relay is reflected in the container's `memory.events` file. On
        cgroup v1 hosts the file does not exist and the check returns False,
        preserving the previous behavior.

        Args:
            container_id: The container to inspect.

        Returns:
            True if the `oom_kill` counter is non-zero.
        """
        proc = await asyncio.create_subprocess_exec(
            self.container_runtime,
            "exec",
            container_id,
            "cat",
            "/sys/fs/cgroup/memory.events",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await proc.communicate()
        for line in stdout.decode("utf-8").splitlines():
            if line.startswith("oom_kill "):
                try:
                    return int(line.split()[1]) > 0
                except (IndexError, ValueError):
                    return False
        return False

    # ── OOM handling ───────────────────────────────────────────────────────────

    async def _handle_oom_kill(self) -> tuple[int, str, SandboxMemoryError]:
        """Record OOM state and close the container.

        Returns:
            A (exit_code, stderr, error) tuple for the caller to assign.
        """
        current_limit = self.config.max_memory_mb
        stderr = (
            f"Memory limit exceeded (current limit: {current_limit}MB). "
            f"Try increasing max_memory_mb."
        )
        await self.close_async()
        return 137, stderr, SandboxMemoryError(stderr)

    # ── Health check ──────────────────────────────────────────────────────────

    def ping(self) -> bool:
        """Check if the container and daemon are responsive.

        Returns:
            True if the daemon responds successfully within 5 seconds.
        """
        if not self.container_id or not self._relay_proc:
            return False
        try:
            resp = run_sync(
                self._relay_exchange({"type": "ping"}, timeout=_PING_TIMEOUT_SEC)
            )
            return resp.get("success", False)
        except Exception:
            return False

    # ── Resource limits ───────────────────────────────────────────────────────

    async def update_resource_limits_async(
        self, memory_mb: int | None = None, cpus: float | None = None
    ) -> None:
        """Update container resource limits at runtime via `podman update` / `docker update`.

        Args:
            memory_mb: New memory limit in MB, or None to keep current.
            cpus: New CPU limit, or None to keep current.

        Raises:
            RuntimeError: If the update command fails.
        """
        if not self.container_id:
            return
        if memory_mb is not None:
            self.config.max_memory_mb = memory_mb
        if cpus is not None:
            self.config.max_cpus = cpus

        cmd = [self.container_runtime, "update"]
        mem = memory_mb if memory_mb is not None else self.config.max_memory_mb
        cpu = cpus if cpus is not None else self.config.max_cpus
        if mem is not None:
            cmd.extend(["--memory", f"{mem}m"])
        if cpu is not None:
            cmd.extend(["--cpus", str(cpu)])
        if len(cmd) <= 2:
            return
        cmd.append(self.container_id)

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await proc.communicate()
        if proc.returncode != 0:
            raise RuntimeError(
                f"Failed to update resource limits: {stderr.decode().strip()}"
            )
        logger.info(
            f"Updated resource limits for {self.container_name}: "
            f"memory={mem}M, cpus={cpu}"
        )

    def update_resource_limits(
        self, memory_mb: int | None = None, cpus: float | None = None
    ) -> None:
        """Synchronous wrapper around `update_resource_limits_async`."""
        run_sync(self.update_resource_limits_async(memory_mb=memory_mb, cpus=cpus))

    # ── Package installation ──────────────────────────────────────────────────

    def install_packages(self, packages: list[str]) -> InstallResult:
        """Install PyPI packages inside the sandbox synchronously.

        Args:
            packages: List of PyPI package names to install.

        Returns:
            An `InstallResult` with success status, output, and error.
        """
        return run_sync(self.install_packages_async(packages))

    async def install_packages_async(self, packages: list[str]) -> InstallResult:
        """Install PyPI packages inside the container asynchronously.

        Args:
            packages: List of PyPI package names to install.

        Returns:
            An `InstallResult` with success status, output, and error.
        """
        await self._start_container()
        if not packages:
            return InstallResult(success=True, output="No packages to install")

        if not self.config.enable_network and not self.config.enable_package_cache:
            return InstallResult(
                success=False,
                error=(
                    f"Cannot install packages ({', '.join(packages)}): "
                    "network access and package cache are both disabled. "
                    "Enable at least one of `enable_network` or `enable_package_cache`."
                ),
            )

        success, output = await self._install_packages(packages)
        if success:
            self.installed_packages.update(packages)
        return InstallResult(success=success, output=output)

    async def _install_packages(self, packages: list[str]) -> tuple[bool, str]:
        """Install PyPI packages inside the container.

        Sends an install request to the daemon via the relay. When
        network is disabled and package cache is enabled, passes the
        `offline` flag so that uv uses the local cache only.

        Args:
            packages: List of PyPI package names to install.

        Returns:
            A `(success, output)` tuple.
        """
        payload: dict[str, Any] = {"packages": packages}
        if not self.config.enable_network and self.config.enable_package_cache:
            payload["offline"] = True
        res_data = await self._send_request(payload)
        return res_data.get("success", False), res_data.get(
            "output", ""
        ) + "\n" + res_data.get("error", "")

    # ── Execution (async is the primary implementation) ───────────────────────

    async def run_async(
        self,
        code: str,
        max_duration_sec: float | None = None,
        max_memory_mb: int | None = None,
        dependencies: list[str] | None = None,
        ast_tree: ast.Module | None = None,
        **kwargs: Any,
    ) -> SandboxExecution:
        """Execute Python code asynchronously in the container sandbox.

        Starts the container on first call, detects and installs required
        dependencies, then sends the code to the daemon for execution.

        Args:
            code: Python source code to execute.
            max_duration_sec: Override per-call time limit.
            max_memory_mb: Ignored for container (container-level limit applies).
                A warning is logged if this differs from the config.
            dependencies: Additional PyPI packages to install.
            **kwargs: Additional keyword arguments forwarded to the daemon,
                including `env_vars` and `external_functions`.

        Returns:
            A `SandboxExecution` with the result.

        Example:
            >>> async with ContainerSandbox() as sb:
            ...     res = await sb.run_async("import numpy; numpy.__version__")
        """
        duration = max_duration_sec or self.max_duration_sec or 10.0

        if max_memory_mb is not None and max_memory_mb != self.config.max_memory_mb:
            logger.warning(
                f"Per-call max_memory_mb={max_memory_mb} is ignored for container sandbox sessions. "
                f"The container-level limit ({self.config.max_memory_mb} MB) applies. "
                "Set max_memory_mb on the SandboxConfig instead."
            )

        await self._start_container()

        detected_deps = detect_dependencies(
            code, self.module_mapping, ast_tree=ast_tree
        )
        all_deps = set(detected_deps)
        if dependencies:
            all_deps.update(dependencies)

        new_deps = [dep for dep in all_deps if dep not in self.installed_packages]
        install_success = True
        install_output = ""

        if new_deps:
            if not self.config.enable_network and not self.config.enable_package_cache:
                install_success = False
                install_output = (
                    f"Third-party packages detected ({', '.join(new_deps)}), "
                    "but network access and package cache are both disabled. "
                    "Enable at least one of `enable_network` or `enable_package_cache` "
                    "to install packages."
                )
            else:
                install_success, install_output = await self._install_packages(new_deps)
                if install_success:
                    self.installed_packages.update(new_deps)

        file_tracker = FileChangesTracker(self.workspace_dirs)

        start_time = datetime.datetime.now(datetime.timezone.utc)
        sandbox_input = SandboxInput(
            code=code,
            dependencies=list(all_deps),
            max_duration_sec=duration,
        )

        stdout = ""
        stderr = ""
        result = None
        success = False
        exit_code = 0
        timed_out = False
        memory_limit_hit = False
        errors: list[SandboxError] = []
        rich_outputs_list: list[RichOutput] = []

        if not install_success:
            exit_code = 1
            stderr = f"Failed to install dependencies {new_deps}:\n{install_output}"
            errors.append(
                SandboxError(f"Dependency installation failed: {install_output}")
            )
        else:
            payload: dict[str, Any] = {
                "code": code,
                "max_output_bytes": self.max_output_bytes,
            }
            env_vars = kwargs.pop("env_vars", None)
            if env_vars:
                payload["env_vars"] = env_vars
            ext_funcs = kwargs.pop("external_functions", None)
            if ext_funcs:
                serialized = {}
                for name, func in ext_funcs.items():
                    try:
                        serialized[name] = inspect.getsource(func)
                    except (OSError, TypeError):
                        logger.warning(
                            f"Could not serialize external function {name!r}: "
                            f"inspect.getsource failed (function may be a lambda, builtin, "
                            f"or C extension). Skipping."
                        )
                if serialized:
                    payload["external_functions"] = serialized
            for key in _CONTAINER_SANDBOX_PARAMS:
                kwargs.pop(key, None)
            if kwargs:
                payload["inputs"] = kwargs

            try:
                res_data = await self._send_request_with_restart(
                    payload, timeout=duration
                )
                success = res_data.get("success", False)
                stdout = res_data.get("stdout", "")
                stderr = res_data.get("stderr", "")
                result = res_data.get("result")

                if not success:
                    exit_code = 1
                    if res_data.get("error"):
                        err_msg = res_data["error"]
                        if self._readonly and is_readonly_error(err_msg):
                            errors.append(
                                SandboxPermissionError(
                                    "Write access denied: sandbox is in read-only mode. "
                                    "Call grant_write_access() to enable writes."
                                )
                            )
                        else:
                            errors.append(SandboxRuntimeError(err_msg))

                for ro in res_data.get("rich_outputs", []):
                    rich_outputs_list.append(
                        RichOutput(mime_type=ro["mime_type"], content=ro["content"])
                    )

            except subprocess.TimeoutExpired:
                timed_out = True
                exit_code = 124
                stderr = f"Execution timed out after {duration} seconds."
                errors.append(SandboxTimeoutError(stderr))
            except MemoryError:
                memory_limit_hit = True
                exit_code, stderr, err = await self._handle_oom_kill()
                errors.append(err)
            except json.JSONDecodeError:
                if await self._was_container_oom_killed():
                    memory_limit_hit = True
                    exit_code, stderr, err = await self._handle_oom_kill()
                    errors.append(err)
                else:
                    exit_code = 1
                    stderr = "Invalid JSON response from daemon"
                    errors.append(SandboxError(stderr))
            except Exception as e:
                exit_code = 1
                stderr = f"Internal error during execution: {e}"
                errors.append(SandboxError(stderr))

        end_time = datetime.datetime.now(datetime.timezone.utc)
        exec_duration = (end_time - start_time).total_seconds()

        is_valid_python = (
            "SyntaxError" not in stderr and "_IncompleteInputError" not in stderr
        )

        return SandboxExecution(
            stdout=stdout.strip(),
            stderr=stderr.strip(),
            errors=errors if errors else None,
            rich_outputs=rich_outputs_list if rich_outputs_list else None,
            file_changes=file_tracker.compute(),
            is_valid_python=is_valid_python,
            exit_code=exit_code,
            start_time=start_time,
            end_time=end_time,
            duration_sec=exec_duration,
            timed_out=timed_out,
            memory_limit_hit=memory_limit_hit,
            inputs=sandbox_input,
            result=result,
        )

    # ── Sync wrapper (delegates to async via background loop) ─────────────────

    def run(
        self,
        code: str,
        max_duration_sec: float | None = None,
        max_memory_mb: int | None = None,
        dependencies: list[str] | None = None,
        ast_tree: ast.Module | None = None,
        **kwargs: Any,
    ) -> SandboxExecution:
        """Execute Python code synchronously in the container sandbox.

        Delegates to `run_async` via the background event loop.

        Args:
            code: Python source code to execute.
            max_duration_sec: Override per-call time limit.
            max_memory_mb: Ignored for container (container-level limit applies).
            dependencies: Additional PyPI packages to install.
            ast_tree: Pre-parsed AST (avoids re-parsing for dependency detection).
            **kwargs: Additional keyword arguments for the daemon.

        Returns:
            A `SandboxExecution` with the result.
        """
        return run_sync(
            self.run_async(
                code,
                max_duration_sec=max_duration_sec,
                max_memory_mb=max_memory_mb,
                dependencies=dependencies,
                ast_tree=ast_tree,
                **kwargs,
            )
        )

    # ── Session management ───────────────────────────────────────────────────

    def reset_session(self) -> None:
        """Reset the daemon's execution state (clears namespaces).

        Sends a `{"type": "reset"}` request to the daemon. Does not
        restart the container.
        """
        if self.container_id:
            try:
                run_sync(
                    self._send_request(
                        {"type": "reset"}, timeout=_ADMIN_REQUEST_TIMEOUT_SEC
                    )
                )
            except Exception:
                pass

    async def _cleanup_container_async(self) -> None:
        """Asynchronously stop and remove the container and relay process."""
        logger.info(f"Cleaning up container {self.container_name}...")
        if self._relay_proc:
            try:
                self._relay_proc.kill()
            except Exception:
                pass
            self._relay_proc = None
        if self.container_id:
            proc = await asyncio.create_subprocess_exec(
                self.container_runtime,
                "stop",
                "--time",
                "0",
                self.container_id,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            await proc.communicate()
            proc = await asyncio.create_subprocess_exec(
                self.container_runtime,
                "rm",
                self.container_id,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            await proc.communicate()
        self.container_id = None
        self.container_name = None
        self.installed_packages.clear()

    async def close_async(self) -> None:
        """Asynchronously stop and remove the container, releasing all resources."""
        if self.container_id:
            await self._cleanup_container_async()

    def close(self) -> None:
        """Synchronously stop and remove the container, releasing all resources."""
        if self.container_id:
            self._cleanup_container()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        await self.close_async()

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass
