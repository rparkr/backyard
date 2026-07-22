"""Unified sandbox that auto-routes code to Monty and transparently upgrades to a container.

`Sandbox` is the primary entrypoint for the backyard library. It delegates
to `MontySandbox` for fast execution and automatically upgrades to `ContainerSandbox`
when the code requires features Monty does not support (third-party imports, class
definitions, `del` statements, etc.).

Usage:
    >>> from backyard import Sandbox
    >>> with Sandbox() as sb:
    ...     result = sb.run("print('hello world')")
    ...     print(result.stdout)
    hello world
"""

from __future__ import annotations

import ast
import os
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, TypeVar
from typing_extensions import Self

from backyard.utils import get_logger, run_sync
from backyard.utils.config import env_bool, env_float, env_int
from backyard.container_sandbox import ContainerSandbox
from backyard.monty_sandbox import MontySandbox
from backyard.errors import SandboxNotSupportedError
from backyard.types import (
    SandboxExecution,
    SandboxType,
)

logger = get_logger(__name__)


class ReplayPhase(StrEnum):
    BEFORE = "before"
    AFTER = "after"
    COMPLETE = "complete"


ReplayProgressCallback = Callable[
    [int, int, SandboxExecution | None, ReplayPhase], None
]
"""Progress callback for history replay.

Args:
    current: 1-based index of the current replay step.
    total: Total number of history entries to replay.
    execution: The `SandboxExecution` result (`None` during `COMPLETE` phase).
    phase: `"before"` (about to execute), `"after"` (executed), or
        `"complete"` (all entries replayed).
"""


_REPLAY_TIME_WARN_THRESHOLD_SEC = 30.0
"""If estimated replay time exceeds this threshold, a warning is logged."""


_T = TypeVar("_T")


def _resolve_param(explicit: _T | None, env_default: _T) -> _T:
    """Return *explicit* if not None, otherwise *env_default*.

    Used in the constructor to implement the precedence
    `explicit argument → env var → hard-coded default`.
    """
    return env_default if explicit is None else explicit


# Modules confirmed to be importable inside pydantic-monty 0.0.18.
# Only third-party packages or unsupported features require the container.
MONTY_SUPPORTED_MODULES = {
    "asyncio",
    "dataclasses",
    "datetime",
    "json",
    "math",
    "os",
    "pathlib",
    "re",
    "sys",
    "typing",
}


@dataclass
class MontyCompatibility:
    """Represent the compatibility of code with the Monty sandbox.

    Attributes:
        is_compatible: Whether the code can run in Monty.
        reason: If incompatible, a human-readable explanation.
        ast_tree: The parsed AST, if the code was successfully parsed.
            Reused downstream to avoid re-parsing for dependency detection
            and async-mode checks.
    """

    is_compatible: bool
    reason: str | None = None
    ast_tree: ast.Module | None = None


class Sandbox:
    """Unified stateful sandbox combining MontySandbox and ContainerSandbox.

    By default starts with MontySandbox and transparently upgrades to ContainerSandbox
    when code requires features Monty does not support (classes, third-party imports, etc.).

    Set `require_container=True` to start with ContainerSandbox directly (skips Monty entirely).
    Set `allow_upgrade_to_container=False` to raise an error on incompatible code.
    """

    def __init__(
        self,
        max_duration_sec: float | None = None,
        max_memory_mb: int | None = None,
        max_cpus: float | None = None,
        enable_network: bool | None = None,
        enable_package_cache: bool | None = None,
        tmpfs_size_mb: int | None = None,
        image_name: str | None = None,
        workspace: list[Path | str] | None = None,
        track_file_changes: bool | None = None,
        require_container: bool | None = None,
        allow_upgrade_to_container: bool | None = None,
        readonly: bool | None = None,
        progress_callback: ReplayProgressCallback | None = None,
    ) -> None:
        """Initialize the unified sandbox.

        By default starts with `MontySandbox` and transparently upgrades
        to `ContainerSandbox` when code requires features Monty does not
        support. Set `require_container=True` to start with the container directly.

        All parameters can be set via `BACKYARD_*` environment variables,
        which take effect when the corresponding argument is not passed.
        Explicit constructor arguments always take precedence over env vars.

        Args:
            max_duration_sec: Maximum execution time per call in seconds.
                Defaults to 10.0 (or `BACKYARD_MAX_DURATION_SEC`).
            max_memory_mb: Maximum memory in MB. Defaults to 128
                (or `BACKYARD_MAX_MEMORY_MB`).
            max_cpus: Maximum CPUs (container only). Defaults to 1.0
                (or `BACKYARD_MAX_CPUS`).
            enable_network: Enable network access (container only).
                Defaults to False (or `BACKYARD_ENABLE_NETWORK`).
            enable_package_cache: Cache PyPI packages on host (container only).
                Defaults to False (or `BACKYARD_ENABLE_PACKAGE_CACHE`).
            tmpfs_size_mb: Size in MB of the in-memory tmpfs for `/tmp`
                inside the container (container only). Defaults to 16.
                Set to 0 to disable.
            image_name: Container image name (container only).
                Defaults to `BACKYARD_IMAGE_NAME` or `None`.
            workspace: Directories/files to mount into the sandbox.
            track_file_changes: Enable file change tracking across calls.
                Defaults to False (or `BACKYARD_TRACK_FILE_CHANGES`).
            require_container: Skip Monty and start with the container directly.
                Defaults to False (or `BACKYARD_REQUIRE_CONTAINER`).
            allow_upgrade_to_container: Allow transparent upgrade to the container.
                Defaults to True (or `BACKYARD_ALLOW_UPGRADE_TO_CONTAINER`).
            readonly: Start in read-only mode (no filesystem writes).
                Defaults to False (or `BACKYARD_READONLY`).
            progress_callback: Optional callback invoked before and after each
                history replay step. Receives `(current, total, execution, phase)`.

        Example:
            >>> sb = Sandbox(max_duration_sec=30.0, readonly=True)
            >>> result = sb.run("print('hello')")
        """
        # Resolve each parameter: explicit argument → env var → hard-coded default.
        max_duration_sec = _resolve_param(
            max_duration_sec, env_float("MAX_DURATION_SEC", 10.0)
        )
        max_memory_mb = _resolve_param(max_memory_mb, env_int("MAX_MEMORY_MB", 128))
        max_cpus = _resolve_param(max_cpus, env_float("MAX_CPUS", 1.0))
        enable_network = _resolve_param(
            enable_network, env_bool("ENABLE_NETWORK", False)
        )
        enable_package_cache = _resolve_param(
            enable_package_cache, env_bool("ENABLE_PACKAGE_CACHE", False)
        )
        image_name = image_name or os.environ.get("BACKYARD_IMAGE_NAME")
        track_file_changes = _resolve_param(
            track_file_changes, env_bool("TRACK_FILE_CHANGES", False)
        )
        require_container = _resolve_param(
            require_container, env_bool("REQUIRE_CONTAINER", False)
        )
        allow_upgrade_to_container = _resolve_param(
            allow_upgrade_to_container,
            env_bool("ALLOW_UPGRADE_TO_CONTAINER", True),
        )
        readonly = _resolve_param(readonly, env_bool("READONLY", False))

        self._require_container = require_container
        self.allow_upgrade_to_container = allow_upgrade_to_container
        self._active_type: SandboxType | None = None
        self._workspace = [Path(p) for p in (workspace or [])]
        self.track_file_changes = track_file_changes
        self._readonly = readonly
        self.progress_callback = progress_callback

        # Separate config dicts per backend since each accepts a different
        # parameter set. Container-only: enable_network, enable_package_cache,
        # image_name, max_cpus. Monty-only: none (it reads from its own config).
        self._container_config: dict[str, Any] = {
            "max_duration_sec": max_duration_sec,
            "max_memory_mb": max_memory_mb,
            "max_cpus": max_cpus,
            "enable_network": enable_network,
            "enable_package_cache": enable_package_cache,
            "tmpfs_size_mb": tmpfs_size_mb,
            "image_name": image_name,
            "workspace": self._workspace,
            "track_file_changes": self.track_file_changes,
            "readonly": readonly,
        }

        self._monty_config: dict[str, Any] = {
            "max_duration_sec": max_duration_sec,
            "max_memory_mb": max_memory_mb,
            "workspace": self._workspace,
            "track_file_changes": self.track_file_changes,
            "readonly": readonly,
        }

        if require_container:
            self.monty: MontySandbox | None = None
            self.container: ContainerSandbox | None = ContainerSandbox(
                **self._container_config
            )
            self._active_type = SandboxType.CONTAINER
        else:
            self.monty = MontySandbox(**self._monty_config)
            self.container = None

        self.history: list[SandboxExecution] = []
        self._monty_needs_replay: bool = False

    def __repr__(self) -> str:
        return (
            f"Sandbox("
            f"max_duration_sec={self.max_duration_sec}, "
            f"max_memory_mb={self.max_memory_mb}, "
            f"max_cpus={self.max_cpus}, "
            f"enable_network={self.enable_network}, "
            f"enable_package_cache={self.enable_package_cache}, "
            f"image_name={self.image_name!r}, "
            f"workspace={self.workspace}, "
            f"track_file_changes={self.track_file_changes}, "
            f"require_container={self._require_container!r}, "
            f"allow_upgrade_to_container={self.allow_upgrade_to_container}, "
            f"readonly={self._readonly!r}"
        )

    # ── Lazy-access helpers ──────────────────────────────────────────────────

    def _get_container(self) -> ContainerSandbox:
        """Lazily create and return the container sandbox instance."""
        if self.container is None:
            self.container = ContainerSandbox(**self._container_config)
        return self.container

    @property
    def active_sandbox_type(self) -> SandboxType | None:
        """Return the sandbox backend currently being used in this session."""
        return self._active_type

    # ── Properties ───────────────────────────────────────────────────────────

    @property
    def max_duration_sec(self) -> float | None:
        """Maximum execution time per call in seconds."""
        return self._monty_config.get("max_duration_sec") or self._container_config.get(
            "max_duration_sec"
        )

    @max_duration_sec.setter
    def max_duration_sec(self, value: float | None) -> None:
        self._monty_config["max_duration_sec"] = value
        self._container_config["max_duration_sec"] = value
        if self.monty:
            if self._active_type == SandboxType.MONTY:
                self._monty_needs_replay = True
            self.monty.max_duration_sec = value
        if self.container:
            self.container.max_duration_sec = value

    @property
    def max_memory_mb(self) -> int | None:
        """Maximum memory in MB."""
        return self._monty_config.get("max_memory_mb") or self._container_config.get(
            "max_memory_mb"
        )

    @max_memory_mb.setter
    def max_memory_mb(self, value: int | None) -> None:
        self._monty_config["max_memory_mb"] = value
        self._container_config["max_memory_mb"] = value
        if self.monty:
            if self._active_type == SandboxType.MONTY:
                self._monty_needs_replay = True
            self.monty.max_memory_mb = value
        if self.container:
            self.container.max_memory_mb = value

    @property
    def max_cpus(self) -> float | None:
        """Maximum number of CPUs (container only)."""
        return self._container_config.get("max_cpus")

    @max_cpus.setter
    def max_cpus(self, value: float | None) -> None:
        self._container_config["max_cpus"] = value
        if self.container:
            self.container.max_cpus = value

    @property
    def enable_network(self) -> bool | None:
        """Whether network access is enabled (container only)."""
        return self._container_config.get("enable_network")

    @enable_network.setter
    def enable_network(self, value: bool | None) -> None:
        self._container_config["enable_network"] = value
        if self.container:
            self.container.enable_network = value

    @property
    def enable_package_cache(self) -> bool | None:
        """Whether PyPI package caching is enabled (container only)."""
        return self._container_config.get("enable_package_cache")

    @enable_package_cache.setter
    def enable_package_cache(self, value: bool | None) -> None:
        self._container_config["enable_package_cache"] = value
        if self.container:
            self.container.enable_package_cache = value

    @property
    def image_name(self) -> str | None:
        """Container image name (container only)."""
        return self._container_config.get("image_name")

    @image_name.setter
    def image_name(self, value: str) -> None:
        self._container_config["image_name"] = value
        if self.container:
            self.container.image_name = value

    @property
    def workspace(self) -> list[Path]:
        """Directories and files mounted into the sandbox."""
        return self._workspace

    @workspace.setter
    def workspace(self, paths: list[Path | str]) -> None:
        normalized = [Path(p) for p in paths]
        self._workspace = normalized
        self._monty_config["workspace"] = normalized
        self._container_config["workspace"] = normalized
        if self.monty:
            self.monty.workspace = normalized
        if self.container:
            self.container.workspace = normalized

    @property
    def readonly(self) -> bool:
        return self._readonly

    @readonly.setter
    def readonly(self, value: bool) -> None:
        self._apply_readonly_state(value)

    # ── Lifecycle ────────────────────────────────────────────────────────────

    def clear(self) -> None:
        """Reset execution state and history for both sandboxes."""
        self.history.clear()
        self._active_type = None
        self._monty_needs_replay = False
        if self.monty:
            self.monty.clear()
        if self.container:
            self.container.close()

    def reset_session(self) -> None:
        """Lightweight reset that clears history/type/REPL but preserves the running container."""
        self.history.clear()
        self._active_type = None
        self._monty_needs_replay = False
        if self.monty:
            self.monty.clear()
        if self.container:
            self.container.reset_session()

    # ── Health check & resource limits ──────────────────────────────────────

    def ping(self) -> bool:
        """Check if the sandbox backend is responsive.

        Returns:
            True if the container is running and responsive, or
            True for Monty (which doesn't rely on a daemon so it is always responsive).
        """
        if self.container and self.container.container_id:
            return self.container.ping()
        return True

    def update_resource_limits(
        self, memory_mb: int | None = None, cpus: float | None = None
    ) -> None:
        """Update memory and CPU limits at runtime.

        Args:
            memory_mb: New memory limit in MB, or None to keep current.
            cpus: New CPU limit, or None to keep current.
        """
        if memory_mb is not None:
            self.max_memory_mb = memory_mb
        if cpus is not None:
            self.max_cpus = cpus

    # ── Upgrade ──────────────────────────────────────────────────────────────

    def _build_replay_kwargs(self, exec_result: SandboxExecution) -> dict[str, Any]:
        """Extract replay kwargs from a previous SandboxExecution."""
        inp = exec_result.inputs
        if inp is None:
            return {}
        kwargs: dict[str, Any] = {}
        if inp.env_vars:
            kwargs["env_vars"] = inp.env_vars
        if inp.external_functions:
            kwargs["external_functions"] = inp.external_functions
        if inp.inputs:
            kwargs.update(inp.inputs)
        if inp.dependencies:
            kwargs["dependencies"] = inp.dependencies
        return kwargs

    async def _replay_history(
        self,
        run_fn: Any,
        *,
        log_label: str = "target",
    ) -> list[SandboxExecution]:
        """Re-issue all previous history entries to a new backend.

        Used after upgrading to the container or changing resource limits to
        restore session state.

        Estimates total replay time from stored `duration_sec` values and
        logs a warning if it exceeds `_REPLAY_TIME_WARN_THRESHOLD_SEC` (30s).
        Invokes `self.progress_callback` (if set) before and after each block.

        Args:
            run_fn: The backend's `run_async` coroutine function.
            log_label: Label for log messages (e.g. `"Container"`).

        Returns:
            New list of `SandboxExecution` results from replay.
        """
        if not self.history:
            return []

        total_estimated = sum(
            e.duration_sec for e in self.history if e.inputs is not None
        )
        if total_estimated > _REPLAY_TIME_WARN_THRESHOLD_SEC:
            logger.warning(
                f"Replaying {len(self.history)} code blocks in {log_label} "
                f"may take ~{total_estimated:.1f}s "
                f"(estimated from prior execution times)"
            )

        total = len(self.history)
        new_history: list[SandboxExecution] = []
        for i, exec_result in enumerate(self.history):
            inp = exec_result.inputs
            callback = self.progress_callback

            if inp is None:
                new_history.append(exec_result)
                if callback:
                    callback(i + 1, total, exec_result, ReplayPhase.AFTER)
                continue

            if callback:
                callback(i + 1, total, None, ReplayPhase.BEFORE)

            logger.debug(
                f"Replaying history code block {i + 1}/{total} in {log_label}..."
            )
            kwargs = self._build_replay_kwargs(exec_result)
            res = await run_fn(
                inp.code, max_duration_sec=inp.max_duration_sec, **kwargs
            )
            new_history.append(res)

            if callback:
                callback(i + 1, total, res, ReplayPhase.AFTER)

            if res.failed:
                logger.warning(
                    f"Replay code block {i + 1} failed in {log_label}: {res.stdout}\n{res.stderr}"
                )

        if self.progress_callback:
            self.progress_callback(total, total, None, ReplayPhase.COMPLETE)

        return new_history

    def upgrade_to_container(self) -> None:
        """Upgrade the current session to a container sandbox, replaying history to restore state."""
        if self._active_type == SandboxType.CONTAINER:
            return
        logger.info("Upgrading sandbox to container-backed environment...")
        container = self._get_container()
        self._active_type = SandboxType.CONTAINER
        if self.monty:
            self.monty.clear()
        self.history = run_sync(
            self._replay_history(container.run_async, log_label="Container")
        )

    async def upgrade_to_container_async(self) -> None:
        """Asynchronously upgrade the current session to a container, replaying history."""
        if self._active_type == SandboxType.CONTAINER:
            return
        logger.info(
            "Upgrading sandbox asynchronously to container-backed environment..."
        )
        container = self._get_container()
        self._active_type = SandboxType.CONTAINER
        if self.monty:
            self.monty.clear()
        self.history = await self._replay_history(
            container.run_async, log_label="Container"
        )

    # ── Read-only mode control ──────────────────────────────────────────────

    def _apply_readonly_state(self, readonly: bool) -> None:
        """Apply readonly state to configs and backends (without replay)."""
        self._readonly = readonly
        self._monty_config["readonly"] = readonly
        self._container_config["readonly"] = readonly
        if self.monty:
            if readonly:
                self.monty.revoke_write_access()
            else:
                self.monty.grant_write_access()
        if self.container:
            if readonly:
                self.container.revoke_write_access()
            else:
                self.container.grant_write_access()

    def grant_write_access(self) -> None:
        """Switch to read-write mode, granting the sandbox permission to write files.

        For container-backed sessions this restarts the container with read-write mounts
        and replays execution history to restore session state.
        """
        if not self._readonly:
            return
        self._apply_readonly_state(False)
        if self._active_type == SandboxType.CONTAINER and self.container:
            self.history = run_sync(
                self._replay_history(self.container.run_async, log_label="Container")
            )

    def revoke_write_access(self) -> None:
        """Switch to read-only mode, blocking write operations to mounted files.

        For container-backed sessions this restarts the container with read-only mounts
        and replays execution history to restore session state.
        """
        if self._readonly:
            return
        self._apply_readonly_state(True)
        if self._active_type == SandboxType.CONTAINER and self.container:
            self.history = run_sync(
                self._replay_history(self.container.run_async, log_label="Container")
            )

    async def grant_write_access_async(self) -> None:
        """Async version of grant_write_access()."""
        if not self._readonly:
            return
        self._apply_readonly_state(False)
        if self._active_type == SandboxType.CONTAINER and self.container:
            self.history = await self._replay_history(
                self.container.run_async, log_label="Container"
            )

    async def revoke_write_access_async(self) -> None:
        """Async version of revoke_write_access()."""
        if self._readonly:
            return
        self._apply_readonly_state(True)
        if self._active_type == SandboxType.CONTAINER and self.container:
            self.history = await self._replay_history(
                self.container.run_async, log_label="Container"
            )

    def _replay_monty_history(self) -> None:
        """Replay history in Monty after a resource limit change, if needed.

        MontyRepl creates its ResourceLimits at construction time and cannot
        update them afterward. To apply new limits (e.g. a higher max_duration
        or max_memory), we must recreate the REPL and replay all prior code
        blocks to restore session state. This is a workaround that could be
        eliminated if Monty adds support for live limit updates upstream.
        """
        if not self._monty_needs_replay or not self.history:
            return
        assert self.monty is not None
        logger.info("Replaying history in Monty to restore state after limit change...")
        self.monty.clear()
        self.history = run_sync(
            self._replay_history(self.monty.run_async, log_label="Monty")
        )
        self._monty_needs_replay = False

    async def _replay_monty_history_async(self) -> None:
        """Async version of `_replay_monty_history`."""
        if not self._monty_needs_replay or not self.history:
            return
        assert self.monty is not None
        logger.info("Replaying history in Monty to restore state after limit change...")
        self.monty.clear()
        self.history = await self._replay_history(
            self.monty.run_async, log_label="Monty"
        )
        self._monty_needs_replay = False

    # ── Target resolution ───────────────────────────────────────────────────

    def _resolve_target_type(self, code: str) -> tuple[SandboxType, ast.Module | None]:
        """Determine target backend, checking Monty compatibility.

        Returns a `(target_type, ast_tree)` tuple. The parsed AST tree is
        passed downstream to avoid re-parsing for dependency detection and
        async-mode checks. When the result is CONTAINER but the active type
        was not already CONTAINER, the caller must perform the upgrade.
        """
        if self._require_container:
            return SandboxType.CONTAINER, None
        if self._active_type == SandboxType.CONTAINER:
            return SandboxType.CONTAINER, None

        compatibility = self._can_run_in_monty(code)
        if not compatibility.is_compatible:
            if self.allow_upgrade_to_container:
                return SandboxType.CONTAINER, compatibility.ast_tree
            raise SandboxNotSupportedError(
                f"The code block is incompatible with Monty. Reason: {compatibility.reason}. "
                "You can modify the code to remove the unsupported features, or upgrade the sandbox "
                "session to a container (which supports all python packages/features) by calling `.upgrade_to_container()` "
                "or running with `allow_upgrade_to_container=True`."
            )
        return SandboxType.MONTY, compatibility.ast_tree

    # ── Execution dispatch ──────────────────────────────────────────────────

    def _run_on_active_backend(
        self,
        code: str,
        max_duration_sec: float | None = None,
        max_memory_mb: int | None = None,
        ast_tree: ast.Module | None = None,
        **kwargs: Any,
    ) -> SandboxExecution:
        """Execute code on the active backend and track history.

        Args:
            code: Python source code to execute.
            max_duration_sec: Override per-call time limit.
            max_memory_mb: Override per-call memory limit.
            ast_tree: Pre-parsed AST (avoids re-parsing for dependency detection).
            **kwargs: Additional keyword arguments for the backend.
        """
        if self._active_type == SandboxType.MONTY:
            assert self.monty is not None
            self._replay_monty_history()
            res = self.monty.run(
                code,
                max_duration_sec=max_duration_sec,
                max_memory_mb=max_memory_mb,
                ast_tree=ast_tree,
                **kwargs,
            )
        else:
            container = self._get_container()
            res = container.run(
                code,
                max_duration_sec=max_duration_sec,
                max_memory_mb=max_memory_mb,
                ast_tree=ast_tree,
                **kwargs,
            )
        if res.success:
            self.history.append(res)
        return res

    async def _run_on_active_backend_async(
        self,
        code: str,
        max_duration_sec: float | None = None,
        max_memory_mb: int | None = None,
        ast_tree: ast.Module | None = None,
        **kwargs: Any,
    ) -> SandboxExecution:
        """Async version of _run_on_active_backend."""
        if self._active_type == SandboxType.MONTY:
            assert self.monty is not None
            await self._replay_monty_history_async()
            res = await self.monty.run_async(
                code,
                max_duration_sec=max_duration_sec,
                max_memory_mb=max_memory_mb,
                ast_tree=ast_tree,
                **kwargs,
            )
        else:
            container = self._get_container()
            res = await container.run_async(
                code,
                max_duration_sec=max_duration_sec,
                max_memory_mb=max_memory_mb,
                ast_tree=ast_tree,
                **kwargs,
            )
        if res.success:
            self.history.append(res)
        return res

    # ── Sync execution ───────────────────────────────────────────────────────

    def run(
        self,
        code: str,
        max_duration_sec: float | None = None,
        max_memory_mb: int | None = None,
        **kwargs: Any,
    ) -> SandboxExecution:
        """Execute Python code in the unified sandbox (single code block).

        Automatically detects whether the code can run in Monty and upgrades
        to a container transparently if needed (unless `allow_upgrade_to_container`
        is False).

        Args:
            code: Python source code to execute.
            max_duration_sec: Override the per-call time limit.
            max_memory_mb: Override the per-call memory limit.
            **kwargs: Additional keyword arguments forwarded to the backend
                (e.g. `env_vars`, `external_functions`, `dependencies`).

        Returns:
            A `SandboxExecution` with the result.

        Raises:
            SandboxNotSupportedError: If the code is incompatible with Monty
                and `allow_upgrade_to_container` is False.

        Example:
            >>> with Sandbox() as sb:
            ...     res = sb.run("import math; math.sqrt(16)")
            ...     print(res.result)
            4.0
        """
        target_type, ast_tree = self._resolve_target_type(code)
        if (
            target_type == SandboxType.CONTAINER
            and self._active_type != SandboxType.CONTAINER
        ):
            self.upgrade_to_container()
        self._active_type = target_type
        return self._run_on_active_backend(
            code,
            max_duration_sec=max_duration_sec,
            max_memory_mb=max_memory_mb,
            ast_tree=ast_tree,
            **kwargs,
        )

    # ── Async execution ──────────────────────────────────────────────────────

    async def run_async(
        self,
        code: str,
        max_duration_sec: float | None = None,
        max_memory_mb: int | None = None,
        **kwargs: Any,
    ) -> SandboxExecution:
        """Asynchronously execute Python code in the unified sandbox (single code block).

        Args:
            code: Python source code to execute.
            max_duration_sec: Override the per-call time limit.
            max_memory_mb: Override the per-call memory limit.
            **kwargs: Additional keyword arguments forwarded to the backend.

        Returns:
            A `SandboxExecution` with the result.

        Example:
            >>> async with Sandbox() as sb:
            ...     res = await sb.run_async("1 + 1")
            ...     print(res.result)
            2
        """
        target_type, ast_tree = self._resolve_target_type(code)
        if (
            target_type == SandboxType.CONTAINER
            and self._active_type != SandboxType.CONTAINER
        ):
            await self.upgrade_to_container_async()
        self._active_type = target_type
        return await self._run_on_active_backend_async(
            code,
            max_duration_sec=max_duration_sec,
            max_memory_mb=max_memory_mb,
            ast_tree=ast_tree,
            **kwargs,
        )

    # ── Compatibility check ──────────────────────────────────────────────────

    def _can_run_in_monty(self, code: str) -> MontyCompatibility:
        """Check if the code is compatible with Monty.

        Returns a `MontyCompatibility` with the parsed AST tree stored in
        `ast_tree` when parsing succeeds. The caller passes this tree
        downstream to avoid re-parsing for dependency detection and
        async-mode checks.
        """
        if any(len(line) > 65_535 for line in code.split("\n")):
            return MontyCompatibility(
                is_compatible=False,
                reason="Code contains lines longer than 65,536 characters",
            )

        try:
            tree = ast.parse(code)
        except SyntaxError:
            return MontyCompatibility(is_compatible=True)

        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                modules = []
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        modules.append(alias.name.split(".")[0])
                else:
                    if node.module:
                        modules.append(node.module.split(".")[0])

                unsupported_modules = list(set(modules) - MONTY_SUPPORTED_MODULES)
                if unsupported_modules:
                    return MontyCompatibility(
                        is_compatible=False,
                        reason=f"Unsupported module(s): {', '.join(unsupported_modules)}",
                        ast_tree=tree,
                    )

            if isinstance(node, (ast.ClassDef, ast.Match, ast.Delete)):
                feature = "Class"
                if isinstance(node, ast.Match):
                    feature = "Match"
                elif isinstance(node, ast.Delete):
                    feature = "Delete"

                return MontyCompatibility(
                    is_compatible=False,
                    reason=f"Unsupported feature: {feature} declaration",
                    ast_tree=tree,
                )

        return MontyCompatibility(is_compatible=True, ast_tree=tree)

    # ── Close ────────────────────────────────────────────────────────────────

    def close(self) -> None:
        """Close both sandboxes, releasing any container resources."""
        if self.container:
            self.container.close()
        if self.monty:
            self.monty.clear()

    async def close_async(self) -> None:
        """Asynchronously close both sandboxes."""
        if self.container:
            await self.container.close_async()
        if self.monty:
            self.monty.clear()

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
