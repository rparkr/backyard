"""Unified sandbox that routes code between Monty and Container backends.

`Sandbox` is the primary entrypoint for the backyard library. It delegates
to `MontySandbox` for fast execution and converts to `ContainerSandbox`
when the code requires features Monty does not support (third-party imports,
method decorators, `del` statements, etc.).

The `sandbox_type` parameter controls the routing behavior:

- `"auto"` (default): starts with Monty, converts to container when needed.
- `"container"`: starts with the container directly.
- `"monty"`: uses Monty only, raising `SandboxNotSupportedError` on
  unsupported code. Use `convert(SandboxType.CONTAINER)` to switch.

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
from backyard.errors import (
    SandboxConversionError,
    SandboxMemoryError,
    SandboxNotSupportedError,
    SandboxSyntaxError,
    SandboxTimeoutError,
    SandboxTypeCheckError,
)
from backyard.types import (
    InstallResult,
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


# Modules confirmed to be importable inside pydantic-monty 1.7.0.
# Only third-party packages or unsupported features require the container.
MONTY_SUPPORTED_MODULES = {
    "annotationlib",
    "asyncio",
    "base64",
    "binascii",
    "bisect",
    "collections",
    "colorsys",
    "copy",
    "csv",
    "dataclasses",
    "datetime",
    "decimal",
    "fnmatch",
    "functools",
    "hashlib",
    "itertools",
    "json",
    "keyword",
    "math",
    "os",
    "pathlib",
    "posixpath",
    "random",
    "re",
    "stat",
    "statistics",
    "sys",
    "time",
    "tomllib",
    "typing",
    "unicodedata",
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

    By default starts with MontySandbox and transparently converts to ContainerSandbox
    when code requires features Monty does not support (third-party imports,
    unsupported class patterns, etc.).

    The `sandbox_type` parameter controls routing:
    - `"auto"`: starts with Monty, converts to container when needed.
    - `"container"`: starts with the container directly (skips Monty).
    - `"monty"`: Monty-only; raises error on incompatible code.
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
        sandbox_type: SandboxType | str | None = None,
        readonly: bool | None = None,
        max_output_bytes: int | None = None,
        progress_callback: ReplayProgressCallback | None = None,
    ) -> None:
        """Initialize the unified sandbox.

        By default starts with `MontySandbox` and transparently converts
        to `ContainerSandbox` when code requires features Monty does not
        support. Set `sandbox_type="container"` to start with the container
        directly.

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
            sandbox_type: Sandbox backend selection. One of `"auto"`,
                `"monty"`, or `"container"`. Defaults to `"auto"`
                (or `BACKYARD_SANDBOX_TYPE`).
            readonly: Start in read-only mode (no filesystem writes).
                Defaults to False (or `BACKYARD_READONLY`).
            max_output_bytes: Maximum bytes for JSON-serialized output before
                truncation. Defaults to 10 MiB (or `BACKYARD_MAX_OUTPUT_BYTES`).
            progress_callback: Optional callback invoked before and after each
                history replay step. Receives `(current, total, execution, phase)`.

        Example:
            >>> sb = Sandbox(max_duration_sec=30.0, readonly=True)
            >>> result = sb.run("print('hello')")
        """
        from backyard.utils.config import env_str_enum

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
        readonly = _resolve_param(readonly, env_bool("READONLY", False))
        max_output_bytes = _resolve_param(
            max_output_bytes, env_int("MAX_OUTPUT_BYTES", 10 * 1024 * 1024)
        )

        if sandbox_type is None:
            raw = env_str_enum(
                "SANDBOX_TYPE", "auto", frozenset({"auto", "monty", "container"})
            )
            sandbox_type = SandboxType(raw)
        elif isinstance(sandbox_type, str):
            sandbox_type = SandboxType(sandbox_type)

        self._sandbox_type: SandboxType = sandbox_type
        self._target_type: SandboxType = sandbox_type
        self._active_type: SandboxType | None = None
        self._workspace = [Path(p) for p in (workspace or [])]
        self._readonly = readonly
        self.max_output_bytes = max_output_bytes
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
            "readonly": readonly,
            "max_output_bytes": max_output_bytes,
        }

        self._monty_config: dict[str, Any] = {
            "max_duration_sec": max_duration_sec,
            "max_memory_mb": max_memory_mb,
            "workspace": self._workspace,
            "readonly": readonly,
        }

        if sandbox_type == SandboxType.CONTAINER:
            self.monty: MontySandbox | None = None
            self.container: ContainerSandbox | None = ContainerSandbox(
                **self._container_config
            )
            self._active_type = SandboxType.CONTAINER
        else:
            self.monty = MontySandbox(**self._monty_config)
            self.container = None

        self.history: list[SandboxExecution] = []
        # Internal replay log: every execution that began running, including
        # cells that raised an ordinary Python error after mutating state.
        # `history` stays successful-only for callers; replay uses this log
        # so a converted session reproduces partial mutations faithfully.
        self._replay_log: list[SandboxExecution] = []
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
            f"sandbox_type={self._sandbox_type!r}, "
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

    @property
    def sandbox_type(self) -> SandboxType:
        """The sandbox backend selection strategy.

        Returns the configured `SandboxType` (`AUTO`, `MONTY`,
        or `CONTAINER`). Use :meth:`convert` to change the backend.
        """
        return self._sandbox_type

    # ── Lifecycle ────────────────────────────────────────────────────────────

    def clear(self) -> None:
        """Reset execution state and history for both sandboxes."""
        self.history.clear()
        self._replay_log.clear()
        self._active_type = None
        self._monty_needs_replay = False
        if self.monty:
            self.monty.clear()
        if self.container:
            self.container.close()

    def reset_session(self) -> None:
        """Lightweight reset that clears history/type/session but preserves the running container."""
        self.history.clear()
        self._replay_log.clear()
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

    # ── Conversion ────────────────────────────────────────────────────────────

    def _has_file_changes(self) -> bool:
        """Check whether any file changes exist in the current session."""
        entries = self._replay_log or self.history
        return any(
            e.file_changes is not None and e.file_changes.has_changes for e in entries
        )

    @staticmethod
    def _is_replayable(res: SandboxExecution) -> bool:
        """Return True when an execution began running and may be replayed.

        Cells that never executed (syntax/type-check/conversion failures) and
        cells stopped by a resource limit (whose sandbox heap is untrustworthy
        and whose session is discarded) are excluded. Ordinary runtime errors
        are included: assignments made before the exception persist in a REPL
        session, so omitting the cell would diverge the replayed state.
        """
        if res.inputs is None or not res.is_valid_python:
            return False
        if res.timed_out or res.memory_limit_hit:
            return False
        excluded = (
            SandboxTimeoutError,
            SandboxMemoryError,
            SandboxSyntaxError,
            SandboxTypeCheckError,
            SandboxConversionError,
            SandboxNotSupportedError,
        )
        return not any(isinstance(e, excluded) for e in res.errors or [])

    def _record_execution(self, res: SandboxExecution) -> None:
        """Record an execution in the public history and the replay log.

        Args:
            res: The execution result to record.
        """
        if res.success:
            self.history.append(res)
        if self._is_replayable(res):
            self._replay_log.append(res)

    @staticmethod
    def _contains_host_wrapper(value: Any, _seen: set[int] | None = None) -> bool:
        """Return True when a value graph contains a Monty host-object wrapper.

        Args:
            value: The value to inspect.
            _seen: Object identities already visited, for cycle safety.

        Returns:
            Whether a `ClassInstance` or `ClassType` was found.
        """
        from pydantic_monty import ClassInstance, ClassType

        if _seen is None:
            _seen = set()
        if id(value) in _seen:
            return False
        _seen.add(id(value))
        if isinstance(value, (ClassInstance, ClassType)):
            return True
        if isinstance(value, dict):
            return any(
                Sandbox._contains_host_wrapper(k, _seen)
                or Sandbox._contains_host_wrapper(v, _seen)
                for k, v in value.items()
            )
        if isinstance(value, (list, tuple, set, frozenset)):
            return any(Sandbox._contains_host_wrapper(v, _seen) for v in value)
        # A wrapper stored as an attribute of a user object (e.g. a dataclass
        # holding a wrapped field) must also block conversion.
        fields = getattr(value, "__dict__", None)
        if isinstance(fields, dict):
            return any(
                Sandbox._contains_host_wrapper(v, _seen) for v in fields.values()
            )
        return False

    def _auto_conversion_block_reason(self) -> str | None:
        """Explain why auto-conversion to the container would be unsafe.

        Replaying prior cells on the container re-executes them. That is
        unsafe when a prior cell changed host files, called host functions,
        or received explicit Monty host-object wrappers, none of which a
        container replay can reproduce faithfully.

        Returns:
            A human-readable reason, or `None` when conversion is safe.
        """
        if self._has_file_changes():
            return "the current session has file changes"
        for entry in self._replay_log:
            inp = entry.inputs
            if inp is None:
                continue
            if inp.external_functions:
                return "prior code used external_functions"
            if inp.inputs and self._contains_host_wrapper(inp.inputs):
                return "prior code received wrapped host objects"
        return None

    def _ensure_container_conversion_safe(self, force: bool) -> None:
        """Raise `SandboxNotSupportedError` when explicit conversion would replay unsafely.

        Args:
            force: When True, the caller accepts the unsafe replay and no
                error is raised.

        Raises:
            SandboxNotSupportedError: If replay would be unsafe and `force`
                is False.
        """
        block_reason = self._auto_conversion_block_reason()
        if block_reason is not None and not force:
            raise SandboxNotSupportedError(
                "Refusing to convert to the container-backed sandbox because "
                f"{block_reason} that cannot be safely replayed. "
                "Pass `force=True` to convert anyway, or start a fresh "
                "session with `sandbox.clear()`."
            )

    def _convert_to_container(self) -> None:
        """Convert the current session to a container sandbox, replaying history."""
        if self._active_type == SandboxType.CONTAINER:
            return
        logger.info("Converting sandbox to container-backed environment...")
        container = self._get_container()
        self._active_type = SandboxType.CONTAINER
        if self.monty:
            self.monty.clear()
        self.history = run_sync(
            self._replay_history(container.run_async, log_label="Container")
        )

    async def _convert_to_container_async(self) -> None:
        """Asynchronously convert the current session to a container, replaying history."""
        if self._active_type == SandboxType.CONTAINER:
            return
        logger.info(
            "Converting sandbox asynchronously to container-backed environment..."
        )
        container = self._get_container()
        self._active_type = SandboxType.CONTAINER
        if self.monty:
            self.monty.clear()
        self.history = await self._replay_history(
            container.run_async, log_label="Container"
        )

    def convert(self, target: SandboxType | str, *, force: bool = False) -> None:
        """Convert the sandbox between backends.

        Args:
            target: Target backend — `SandboxType.MONTY`,
                `SandboxType.CONTAINER`, or `SandboxType.AUTO`.
            force: If True and converting to Monty, clears incompatible
                history automatically instead of raising an error. If True
                when converting to the container, replays the session even
                when replay would be unsafe (see `run`).

        Raises:
            SandboxNotSupportedError: If converting to Monty and history
                contains code incompatible with Monty (unless `force=True`),
                or if converting to the container and replay would be unsafe
                (unless `force=True`).
        """
        if isinstance(target, str):
            target = SandboxType(target)

        if target == self._active_type:
            return

        if target == SandboxType.CONTAINER:
            self._ensure_container_conversion_safe(force)
            self._convert_to_container()
            self._sandbox_type = SandboxType.CONTAINER
        elif target == SandboxType.MONTY:
            self._convert_to_monty(force=force)
            self._sandbox_type = SandboxType.MONTY
        elif target == SandboxType.AUTO:
            if self._active_type == SandboxType.CONTAINER:
                return
            self._sandbox_type = SandboxType.AUTO

    async def convert_async(
        self, target: SandboxType | str, *, force: bool = False
    ) -> None:
        """Async version of :meth:`convert`."""
        if isinstance(target, str):
            target = SandboxType(target)

        if target == self._active_type:
            return

        if target == SandboxType.CONTAINER:
            self._ensure_container_conversion_safe(force)
            await self._convert_to_container_async()
            self._sandbox_type = SandboxType.CONTAINER
        elif target == SandboxType.MONTY:
            await self._convert_to_monty_async(force=force)
            self._sandbox_type = SandboxType.MONTY
        elif target == SandboxType.AUTO:
            if self._active_type == SandboxType.CONTAINER:
                return
            self._sandbox_type = SandboxType.AUTO

    # ── Package installation ──────────────────────────────────────────────────

    def install_packages(self, packages: list[str]) -> InstallResult:
        """Install PyPI packages in the sandbox.

        If the sandbox is currently using Monty, raises an error with
        a suggestion to convert to the container backend first.

        Args:
            packages: List of PyPI package names to install.

        Returns:
            An `InstallResult` with success status and output.

        Raises:
            SandboxNotSupportedError: If the Monty backend is active.
                Call `convert(SandboxType.CONTAINER)` first.
        """
        if self._active_type != SandboxType.CONTAINER:
            raise SandboxNotSupportedError(
                "Package installation requires the container-backed sandbox. "
                "Use `.convert(SandboxType.CONTAINER)` to switch to the container."
            )
        container = self._get_container()
        return container.install_packages(packages)

    async def install_packages_async(self, packages: list[str]) -> InstallResult:
        """Async version of :meth:`install_packages`."""
        if self._active_type != SandboxType.CONTAINER:
            raise SandboxNotSupportedError(
                "Package installation requires the container-backed sandbox. "
                "Use `.convert(SandboxType.CONTAINER)` to switch to the container."
            )
        container = self._get_container()
        return await container.install_packages_async(packages)

    def _check_monty_compatibility(self) -> str | None:
        """Check if all history entries are Monty-compatible.

        Returns:
            A reason string if incompatible, or `None` if all entries
            are compatible with Monty.
        """
        for entry in self._replay_log or self.history:
            if entry.inputs and entry.inputs.code:
                compat = self._can_run_in_monty(entry.inputs.code)
                if not compat.is_compatible:
                    return (
                        f"History contains code incompatible with Monty: {compat.reason}. "
                        "Pass `force=True` to convert() to clear history and continue."
                    )
        return None

    def _convert_to_monty(self, *, force: bool = False) -> None:
        """Convert the current session to a Monty sandbox.

        Args:
            force: If True, clears incompatible history automatically.
        """
        if self._active_type == SandboxType.MONTY:
            return

        reason = self._check_monty_compatibility()
        if reason:
            if force:
                self.clear()
                logger.info("Cleared incompatible history for Monty conversion.")
            else:
                raise SandboxNotSupportedError(reason)

        logger.info("Converting sandbox to Monty-backed environment...")
        if self.monty is None:
            self.monty = MontySandbox(**self._monty_config)
        if self.container:
            self.container.close()
            self.container = None
        self._active_type = SandboxType.MONTY
        if self._replay_log or self.history:
            self.history = run_sync(
                self._replay_history(self.monty.run_async, log_label="Monty")
            )

    async def _convert_to_monty_async(self, *, force: bool = False) -> None:
        """Async version of :meth:`_convert_to_monty`."""
        if self._active_type == SandboxType.MONTY:
            return

        reason = self._check_monty_compatibility()
        if reason:
            if force:
                self.clear()
            else:
                raise SandboxNotSupportedError(reason)

        logger.info("Converting sandbox to Monty-backed environment...")
        if self.monty is None:
            self.monty = MontySandbox(**self._monty_config)
        if self.container:
            await self.container.close_async()
            self.container = None
        self._active_type = SandboxType.MONTY
        if self._replay_log or self.history:
            self.history = await self._replay_history(
                self.monty.run_async, log_label="Monty"
            )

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
            The successful results from replay (also stored in `history`).
        """
        entries = list(self._replay_log or self.history)
        if not entries:
            return []

        total_estimated = sum(e.duration_sec for e in entries if e.inputs is not None)
        if total_estimated > _REPLAY_TIME_WARN_THRESHOLD_SEC:
            logger.warning(
                f"Replaying {len(entries)} code blocks in {log_label} "
                f"may take ~{total_estimated:.1f}s "
                f"(estimated from prior execution times)"
            )

        total = len(entries)
        new_history: list[SandboxExecution] = []
        for i, exec_result in enumerate(entries):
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

        # The replayed executions become the new replay log; the public
        # history remains successful-only.
        self._replay_log = [r for r in new_history if self._is_replayable(r)]
        return [r for r in new_history if r.success]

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

        `AsyncMontySession` sets resource limits at checkout time and
        cannot update them afterward. To apply new limits (e.g. max_memory),
        we close the current session, check out a new one from the pool,
        and replay all prior code blocks to restore session state.
        """
        if not self._monty_needs_replay or not (self._replay_log or self.history):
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
        if not self._monty_needs_replay or not (self._replay_log or self.history):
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
        async-mode checks.

        When `sandbox_type` is `"auto"` and code is Monty-incompatible,
        the caller must check that no file changes exist before converting.
        """
        if self._sandbox_type == SandboxType.CONTAINER:
            return SandboxType.CONTAINER, None
        if self._active_type == SandboxType.CONTAINER:
            return SandboxType.CONTAINER, None
        if self._sandbox_type == SandboxType.MONTY:
            compatibility = self._can_run_in_monty(code)
            if not compatibility.is_compatible:
                raise SandboxNotSupportedError(
                    f"The code block is incompatible with Monty. Reason: {compatibility.reason}. "
                    "Use `.convert(SandboxType.CONTAINER)` to switch to the container-backed sandbox "
                    "for full Python package/feature support."
                )
            return SandboxType.MONTY, compatibility.ast_tree

        # sandbox_type is AUTO
        compatibility = self._can_run_in_monty(code)
        if not compatibility.is_compatible:
            return SandboxType.CONTAINER, compatibility.ast_tree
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
        self._record_execution(res)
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
        self._record_execution(res)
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

        When `sandbox_type` is `"auto"` (the default), automatically
        detects whether the code can run in Monty and converts to a container
        transparently if needed. Raises an error if file changes have occurred
        (conversion would replay history and duplicate side effects).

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
                and `sandbox_type` is `"monty"`, or if an auto-conversion
                is needed but file changes exist.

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
            block_reason = self._auto_conversion_block_reason()
            if self._sandbox_type == SandboxType.AUTO and block_reason is not None:
                raise SandboxNotSupportedError(
                    "This code requires the container-backed sandbox, but "
                    f"{block_reason} that cannot be safely replayed. "
                    "Start a fresh session with `sandbox.clear()` or use "
                    '`Sandbox(sandbox_type="container")` from the start.'
                )
            self._convert_to_container()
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

        When `sandbox_type` is `"auto"` (the default), automatically
        detects whether the code can run in Monty and converts to a container
        transparently if needed.

        Args:
            code: Python source code to execute.
            max_duration_sec: Override the per-call time limit.
            max_memory_mb: Override the per-call memory limit.
            **kwargs: Additional keyword arguments forwarded to the backend.

        Returns:
            A `SandboxExecution` with the result.

        Raises:
            SandboxNotSupportedError: If auto-conversion is needed but file
                changes exist.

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
            block_reason = self._auto_conversion_block_reason()
            if self._sandbox_type == SandboxType.AUTO and block_reason is not None:
                raise SandboxNotSupportedError(
                    "This code requires the container-backed sandbox, but "
                    f"{block_reason} that cannot be safely replayed. "
                    "Start a fresh session with `await sandbox.clear()` or use "
                    '`Sandbox(sandbox_type="container")` from the start.'
                )
            await self._convert_to_container_async()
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

            feature_label: str | None = None
            if isinstance(node, ast.Delete):
                feature_label = "Delete"
            elif isinstance(node, ast.AsyncWith):
                feature_label = "async with"
            elif isinstance(node, ast.AsyncFor):
                feature_label = "async for"
            elif isinstance(node, (ast.Yield, ast.YieldFrom)):
                feature_label = "yield"
            elif isinstance(node, ast.TryStar):
                feature_label = "exception groups (try*/except*)"
            elif isinstance(node, ast.TypeAlias):
                feature_label = "type aliases"

            if feature_label is not None:
                return MontyCompatibility(
                    is_compatible=False,
                    reason=f"Unsupported feature: {feature_label} declaration",
                    ast_tree=tree,
                )

            if isinstance(node, ast.ClassDef):
                # Monty supports class definitions, class inheritance from
                # sandbox classes (including `object`), class/function
                # decorators, and native `@dataclass`. Explicit metaclasses
                # and method decorators remain unsupported.
                if any(kw.arg == "metaclass" for kw in node.keywords):
                    return MontyCompatibility(
                        is_compatible=False,
                        reason="Unsupported feature: Metaclass declaration",
                        ast_tree=tree,
                    )
                # Method decorators (@classmethod, @staticmethod, @property)
                # are not yet supported inside class bodies — walk the
                # class subtree for any decorated method.
                for sub in ast.walk(node):
                    if sub is node:
                        continue
                    if (
                        isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef))
                        and sub.decorator_list
                    ):
                        return MontyCompatibility(
                            is_compatible=False,
                            reason="Unsupported feature: Method decorator",
                            ast_tree=tree,
                        )

        return MontyCompatibility(is_compatible=True, ast_tree=tree)

    # ── Close ────────────────────────────────────────────────────────────────

    def close(self) -> None:
        """Close both sandboxes, releasing container and subprocess resources."""
        if self.container:
            self.container.close()
        if self.monty:
            self.monty.close()

    async def close_async(self) -> None:
        """Asynchronously close both sandboxes."""
        if self.container:
            await self.container.close_async()
        if self.monty:
            await self.monty.close_async()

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
