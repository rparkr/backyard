"""Fast, lightweight Python sandbox using `pydantic-monty`.

`MontySandbox` provides lightweight, Python code execution using the `pydantic-monty`
library, a minimal, Rust-based Python interpreter. It supports workspace directory
mounts, resource limits, read-only mode, file change tracking, external function calling,
and optional type checking.

Key features:
  - No container overhead; startup times are extremely fast (usually <5ms)
  - Resource limits (time, memory, allocations, recursion depth)
  - Read-only mode with restricted filesystem access
  - File change tracking
  - External function calling (runs outside of the sandbox)
  - Optional type checking

The module also applies a monkey-patch to `pydantic-monty`'s OS access layer
for compatibility with Python 3.13.
"""

from __future__ import annotations

import ast
import datetime
import inspect
from pathlib import Path, PurePosixPath
from typing import Any, Callable, cast

import pydantic_monty

from backyard.utils import (
    ALWAYS_IGNORED,
    FileChangesTracker,
    GitIgnorePattern,
    get_logger,
    is_binary,
    is_readonly_error,
    parse_gitignore,
    run_sync,
    split_workspace_paths,
)
from backyard.errors import (
    SandboxError,
    SandboxMemoryError,
    SandboxNotSupportedError,
    SandboxPermissionError,
    SandboxRuntimeError,
    SandboxTimeoutError,
)
from backyard.types import (
    FileChanges,
    SandboxConfig,
    SandboxExecution,
    SandboxInput,
)

logger = get_logger(__name__)


# ── Monkey-patch pydantic-monty for Python 3.13 compatibility ──────────────
# TODO: Review and remove after Monty releases an upstream fix for Python 3.13
#       path-part handling. See: _monty.pyi OSAccess._get_entry signature.
import pydantic_monty.os_access as _pm_os  # noqa: E402

_orig_get_entry = _pm_os.OSAccess._get_entry


def _patched_get_entry(self, path: PurePosixPath) -> Any:
    """Monkey-patch for `OSAccess._get_entry` to handle empty path parts on Python 3.13."""
    parts = PurePosixPath(path).parts
    if not parts:
        return self._tree
    return _orig_get_entry(self, path)


_pm_os.OSAccess._get_entry = _patched_get_entry
# ── End monkey-patch ────────────────────────────────────────────────────────


def _collect_ignore_patterns(workspace_dirs: list[Path]) -> frozenset[GitIgnorePattern]:
    """Collect gitignore patterns from workspace directories.

    Combines always-ignored patterns (`.git`, `.venv`, `__pycache__`,
    etc.) with patterns parsed from any `.gitignore` files in the workspace.

    Args:
        workspace_dirs: List of workspace directories to scan for
            `.gitignore` files.

    Returns:
        A frozenset of `GitIgnorePattern` instances.
    """
    ignored: set[GitIgnorePattern] = set()
    for p in ALWAYS_IGNORED:
        ignored.add(GitIgnorePattern(pattern=p, anchored=False))
    for d in workspace_dirs:
        gitignore = d / ".gitignore"
        if gitignore.exists():
            for pattern in parse_gitignore(gitignore):
                ignored.add(pattern)
    return frozenset(ignored)


_WRITE_OPS = frozenset(
    {
        "write",
        "writev",
        "mkdir",
        "makedirs",
        "remove",
        "unlink",
        "rmdir",
        "removedirs",
        "rename",
        "replace",
        "chmod",
        "chown",
        "lchmod",
        "truncate",
        "ftruncate",
        "symlink",
        "link",
        "sendfile",
    }
)


class RestrictedOSAccess(pydantic_monty.OSAccess):
    """Filesystem access layer that enforces read-only mode and gitignore rules.

    Extends `pydantic_monty.OSAccess` to:
      - Block write operations when `_readonly` is `True`
      - Hide files matching gitignore patterns (raises `FileNotFoundError`)

    Attributes:
        _ignore_patterns: Patterns for files/directories that should be hidden.
        _readonly: Whether write operations are blocked.
    """

    _ignore_patterns: frozenset[GitIgnorePattern] = frozenset()
    _readonly: bool = False

    def __init__(
        self,
        *args: Any,
        ignore_patterns: frozenset[GitIgnorePattern] = frozenset(),
        readonly: bool = False,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self._ignore_patterns = ignore_patterns
        self._readonly = readonly

    def dispatch(
        self,
        function_name: Any,
        args: tuple[Any, ...],
        kwargs: dict[str, Any] | None = None,
    ) -> Any:
        """Intercept filesystem operations to enforce read-only mode and ignore rules.

        Args:
            function_name: The name of the filesystem operation (e.g. `"write"`).
            args: Positional arguments to the operation.
            kwargs: Keyword arguments to the operation.

        Returns:
            The result of the underlying filesystem operation.

        Raises:
            PermissionError: If the operation is a write and the sandbox is
                in read-only mode.
            FileNotFoundError: If any path argument matches an ignore pattern.
        """
        if self._readonly and function_name in _WRITE_OPS:
            raise PermissionError(
                "Write access denied: sandbox is in read-only mode. "
                "Call grant_write_access() to enable writes."
            )

        def _has_ignored(path: PurePosixPath | str) -> bool:
            parts = PurePosixPath(path).parts
            for i, part in enumerate(parts[1:], start=1):
                for pat in self._ignore_patterns:
                    if pat.anchored and i != 1:
                        continue
                    if pat.matches(part):
                        return True
            return False

        for arg in args:
            if isinstance(arg, (PurePosixPath, str)):
                if _has_ignored(arg):
                    raise FileNotFoundError(
                        f"Permission denied: Accessing hidden path {arg}"
                    )
        if kwargs:
            for val in kwargs.values():
                if isinstance(val, (PurePosixPath, str)):
                    if _has_ignored(val):
                        raise FileNotFoundError(
                            f"Permission denied: Accessing hidden path {val}"
                        )
        return super().dispatch(function_name, args, kwargs)


_SENTINEL = object()


class MontySandbox:
    """Python sandbox using the `pydantic-monty` REPL.

    Executes Python code in an isolated REPL environment with
    configurable resource limits. Supports workspace directory mounts,
    file change tracking, external function calling, and read-only mode.

    Attributes:
        config: The `SandboxConfig` used to initialize this sandbox.
        repl: The underlying `pydantic_monty.MontyRepl` instance, created
            lazily on first use.
        workspace_dirs: Directories mounted into the sandbox.
        input_files: Individual files mounted into the sandbox.
        track_file_changes: Whether file change tracking is enabled.
    """

    def __init__(
        self,
        max_allocations: int | None = None,
        max_duration_sec: float | None = 10.0,
        max_memory_mb: int | None = 64,
        max_recursion_depth: int | None = 1_000,
        workspace: list[Path | str] | None = None,
        track_file_changes: bool = False,
        readonly: bool = False,
    ) -> None:
        """Initialize a Monty sandbox.

        Args:
            max_allocations: Maximum number of heap allocations. `None`
                means unlimited.
            max_duration_sec: Maximum execution time per call in seconds.
                Defaults to 10.0.
            max_memory_mb: Maximum memory in MB. Defaults to 64.
            max_recursion_depth: Maximum recursion depth. Defaults to 1000.
            workspace: Directories and files to mount into the sandbox.
            track_file_changes: Enable file change tracking across calls.
            readonly: Start in read-only mode.

        Example:
            >>> sb = MontySandbox(max_memory_mb=128)
            >>> result = sb.run("x = [1, 2, 3]; sum(x)")
            >>> result.result
            6
        """
        self.config = SandboxConfig(
            max_allocations=max_allocations,
            max_duration_sec=max_duration_sec,
            max_memory_mb=max_memory_mb,
            max_recursion_depth=max_recursion_depth,
            workspace=workspace,
            track_file_changes=track_file_changes,
        )

        self.repl: pydantic_monty.MontyRepl | None = None
        self._readonly = readonly

        dirs, input_files = split_workspace_paths(workspace or [])
        self.workspace_dirs: list[Path] = dirs
        self.input_files: list[Path] = input_files
        self.track_file_changes = track_file_changes

        self._repl_last_max_duration_sec: float | None | object = _SENTINEL
        self._repl_last_max_memory_mb: int | None | object = _SENTINEL
        self._repl_last_max_allocations: int | None | object = _SENTINEL
        self._repl_last_max_recursion_depth: int | None | object = _SENTINEL
        self._repl_type_check: bool = False
        self._repl_type_check_stubs: str | None = None
        self._repl_dataclass_registry: list[type[Any]] | None = None

    @property
    def max_allocations(self) -> int | None:
        """Maximum number of heap allocations, or `None` if unlimited."""
        return self.config.max_allocations

    @max_allocations.setter
    def max_allocations(self, value: int | None) -> None:
        self.config.max_allocations = value

    @property
    def max_duration_sec(self) -> float | None:
        """Maximum execution time per call in seconds."""
        return self.config.max_duration_sec

    @max_duration_sec.setter
    def max_duration_sec(self, value: float | None) -> None:
        self.config.max_duration_sec = value

    @property
    def max_memory_mb(self) -> int | None:
        """Maximum memory in MB."""
        return self.config.max_memory_mb

    @max_memory_mb.setter
    def max_memory_mb(self, value: int | None) -> None:
        self.config.max_memory_mb = value

    @property
    def max_recursion_depth(self) -> int | None:
        """Maximum recursion depth, or `None` if unlimited."""
        return self.config.max_recursion_depth

    @max_recursion_depth.setter
    def max_recursion_depth(self, value: int | None) -> None:
        self.config.max_recursion_depth = value

    @property
    def workspace(self) -> list[Path]:
        """Directories and files mounted into the sandbox."""
        return self.workspace_dirs + self.input_files

    @workspace.setter
    def workspace(self, paths: list[Path]) -> None:
        dirs, input_files = split_workspace_paths(paths)
        self.workspace_dirs = dirs
        self.input_files = input_files

    def __repr__(self) -> str:
        return (
            f"MontySandbox("
            f"max_allocations={self.max_allocations!r}, "
            f"max_duration_sec={self.max_duration_sec!r}, "
            f"max_memory_mb={self.max_memory_mb!r}, "
            f"max_recursion_depth={self.max_recursion_depth!r}"
            ")"
        )

    @property
    def readonly(self) -> bool:
        """Whether the sandbox is in read-only mode."""
        return self._readonly

    @readonly.setter
    def readonly(self, value: bool) -> None:
        self._readonly = value

    def grant_write_access(self) -> None:
        """Switch to read-write mode, allowing filesystem modifications."""
        self._readonly = False

    def revoke_write_access(self) -> None:
        """Switch to read-only mode, blocking filesystem modifications."""
        self._readonly = True

    def clear(self) -> None:
        """Reset the REPL, discarding all execution state."""
        self.repl = None

    def _get_repl(
        self,
        max_duration_sec: float | None = None,
        max_memory_mb: int | None = None,
        type_check: bool = False,
        type_check_stubs: str | None = None,
        dataclass_registry: list[type[Any]] | None = None,
    ) -> pydantic_monty.MontyRepl:
        """Get or create the Monty REPL, recreating if limits or type-check settings changed.

        MontyRepl's ResourceLimits are set at construction and are immutable.
        To change limits (max duration, memory, etc.) we must create a new
        REPL. The existing REPL's state is preserved via dump/load
        serialization before recreating.

        TODO: This dump/load cycle can be removed if Monty adds live limit
              update support upstream.

        If the resource limits or type-checking configuration have changed
        since the last call, a fresh REPL is created. Otherwise, the existing
        REPL is serialized and deserialized to preserve state.

        Args:
            max_duration_sec: Override per-call time limit.
            max_memory_mb: Override per-call memory limit.
            type_check: Enable type checking.
            type_check_stubs: Type stub source for type checking.
            dataclass_registry: Dataclass types to register with the type checker.

        Returns:
            A configured `pydantic_monty.MontyRepl` instance.
        """
        limits_changed = self.repl is not None and (
            max_duration_sec != self._repl_last_max_duration_sec
            or max_memory_mb != self._repl_last_max_memory_mb
            or self.config.max_allocations != self._repl_last_max_allocations
            or self.config.max_recursion_depth != self._repl_last_max_recursion_depth
        )
        type_changed = self.repl is not None and (
            type_check != self._repl_type_check
            or type_check_stubs != self._repl_type_check_stubs
            or dataclass_registry != self._repl_dataclass_registry
        )
        if self.repl is None or limits_changed or type_changed:
            limits = self._get_monty_resource_limits(
                max_duration_sec=max_duration_sec, max_memory_mb=max_memory_mb
            )
            self.repl = pydantic_monty.MontyRepl(
                limits=limits,
                type_check=type_check,
                type_check_stubs=type_check_stubs,
                dataclass_registry=dataclass_registry,
            )
            self._repl_type_check = type_check
            self._repl_type_check_stubs = type_check_stubs
            self._repl_dataclass_registry = dataclass_registry
            self._repl_last_max_duration_sec = max_duration_sec
            self._repl_last_max_memory_mb = max_memory_mb
            self._repl_last_max_allocations = self.config.max_allocations
            self._repl_last_max_recursion_depth = self.config.max_recursion_depth
        else:
            state = self.repl.dump()
            self.repl = pydantic_monty.MontyRepl.load(
                state,
                dataclass_registry=dataclass_registry,
            )
        return self.repl

    def _setup_mounts(self) -> list[pydantic_monty.MountDir]:
        """Configure virtual mounts for workspace directories.

        Returns:
            A list of `pydantic_monty.MountDir` objects mapping host
            directories to `/sandbox/<dir_name>` in the sandbox.
        """
        mounts: list[pydantic_monty.MountDir] = []
        mode = "read-only" if self._readonly else "read-write"
        for d in self.workspace_dirs:
            if d.exists() and d.is_dir():
                mounts.append(
                    pydantic_monty.MountDir(
                        virtual_path=f"/sandbox/{d.name}",
                        host_path=d,
                        mode=mode,
                    )
                )
        return mounts

    def _setup_os_access(self, env_vars: dict[str, str] | None) -> RestrictedOSAccess:
        """Configure the OS access layer with file mounts, environment, and ignore patterns.

        Reads input files into memory, determines the sandbox root directory,
        and creates a `RestrictedOSAccess` instance.

        Args:
            env_vars: Environment variables to set in the sandbox.

        Returns:
            A configured `RestrictedOSAccess` instance.
        """
        memory_files: list[pydantic_monty.MemoryFile] = []
        for path in self.input_files:
            try:
                if is_binary(path):
                    content = path.read_bytes()
                else:
                    content = path.read_text(encoding="utf-8")
                memory_files.append(pydantic_monty.MemoryFile(path.name, content))
            except Exception as e:
                logger.warning(f"Failed to read input file {path}: {e}")

        root_dir = "/sandbox"
        if self.workspace_dirs:
            root_dir = f"/sandbox/{self.workspace_dirs[0].name}"

        ignore_patterns = _collect_ignore_patterns(self.workspace_dirs)
        return RestrictedOSAccess(
            files=memory_files,
            environ=env_vars,
            root_dir=root_dir,
            ignore_patterns=ignore_patterns,
            readonly=self._readonly,
        )

    # ── Shared execution helpers ────────────────────────────────────────────

    def _build_sandbox_input(
        self,
        code: str,
        max_duration_sec: float | None,
        max_memory_mb: int | None,
        env_vars: dict[str, str] | None,
        external_functions: dict[str, Callable] | None,
        type_check: bool,
        type_check_stubs: str | None,
        dataclass_registry: list[type[Any]] | None,
        kwargs: dict[str, Any],
    ) -> SandboxInput:
        return SandboxInput(
            code=code,
            env_vars=env_vars,
            external_functions=external_functions,
            inputs=kwargs,
            type_check=type_check,
            type_check_stubs=type_check_stubs,
            dataclass_registry=dataclass_registry,
            max_duration_sec=max_duration_sec,
            max_memory_mb=max_memory_mb,
        )

    def _prepare_execution(
        self,
        code: str,
        max_duration_sec: float | None,
        max_memory_mb: int | None,
        env_vars: dict[str, str] | None,
        type_check: bool,
        type_check_stubs: str | None,
        dataclass_registry: list[type[Any]] | None,
    ):
        """Set up common execution environment.

        Returns:
            Tuple of (start_time, file_tracker, repl, os_access, print_statements, capture_print_fn).
        """
        start_time = datetime.datetime.now(datetime.timezone.utc)
        file_tracker = FileChangesTracker(self.workspace_dirs, self.track_file_changes)
        repl = self._get_repl(
            max_duration_sec=max_duration_sec,
            max_memory_mb=max_memory_mb,
            type_check=type_check,
            type_check_stubs=type_check_stubs,
            dataclass_registry=dataclass_registry,
        )
        os_access = self._setup_os_access(env_vars)
        print_statements: list[str] = []

        def capture_print(output_type: str, s: str) -> None:
            if output_type == "stdout" and s.strip():
                print_statements.append(s)

        return (
            start_time,
            file_tracker,
            repl,
            os_access,
            print_statements,
            capture_print,
        )

    def _build_result(
        self,
        start_time: datetime.datetime,
        sandbox_input: SandboxInput,
        result: Any | None,
        print_statements: list[str],
        os_access: RestrictedOSAccess,
        file_tracker: FileChangesTracker,
        exec_error: SandboxError | None,
        code: str,
    ) -> SandboxExecution:
        end_time = datetime.datetime.now(datetime.timezone.utc)
        return self._create_execution_result(
            sandbox_input,
            result,
            print_statements,
            cast(list[pydantic_monty.MemoryFile], os_access.files),
            file_tracker.compute(),
            exec_error,
            start_time,
            end_time,
            self._is_valid_python(code),
        )

    # ── Sync execution ──────────────────────────────────────────────────────

    def run(
        self,
        code: str,
        max_workers: int | None = None,
        max_duration_sec: float | None = None,
        max_memory_mb: int | None = None,
        env_vars: dict[str, str] | None = None,
        external_functions: dict[str, Callable] | None = None,
        type_check: bool = False,
        type_check_stubs: str | None = None,
        dataclass_registry: list[type[Any]] | None = None,
        ast_tree: ast.Module | None = None,
        **kwargs: Any,
    ) -> SandboxExecution:
        """Execute Python code synchronously in the Monty sandbox.

        If the code contains `async`/`await` or async external functions,
        it is automatically delegated to `run_async` via the background
        event loop.

        Args:
            code: Python source code to execute.
            max_workers: Not used (kept for API compatibility).
            max_duration_sec: Override per-call time limit.
            max_memory_mb: Override per-call memory limit.
            env_vars: Environment variables to set in the sandbox.
            external_functions: Mapping of name to callable for injecting
                into the sandbox namespace.
            type_check: Enable type checking.
            type_check_stubs: Type stub source for type checking.
            dataclass_registry: Dataclass types for the type checker.
            **kwargs: Additional named inputs injected into the sandbox
                namespace (e.g. `x=1, y=2`).

        Returns:
            A `SandboxExecution` with the result.

        Example:
            >>> sb = MontySandbox()
            >>> result = sb.run("x * 2", x=21)
            >>> result.result
            42
        """
        if self._requires_async(code, external_functions, ast_tree=ast_tree):
            return run_sync(
                self.run_async(
                    code,
                    max_duration_sec=max_duration_sec,
                    max_memory_mb=max_memory_mb,
                    env_vars=env_vars,
                    external_functions=external_functions,
                    type_check=type_check,
                    type_check_stubs=type_check_stubs,
                    dataclass_registry=dataclass_registry,
                    ast_tree=ast_tree,
                    **kwargs,
                )
            )

        sandbox_input = self._build_sandbox_input(
            code,
            max_duration_sec,
            max_memory_mb,
            env_vars,
            external_functions,
            type_check,
            type_check_stubs,
            dataclass_registry,
            kwargs,
        )
        start_time, file_tracker, repl, os_access, print_statements, capture_print = (
            self._prepare_execution(
                code,
                max_duration_sec,
                max_memory_mb,
                env_vars,
                type_check,
                type_check_stubs,
                dataclass_registry,
            )
        )
        mounts = self._setup_mounts()

        exec_error: SandboxError | None = None
        result: Any = None

        try:
            result = repl.feed_run(
                code,
                inputs=kwargs if kwargs else None,
                external_functions=external_functions,
                print_callback=capture_print,
                mount=mounts,
                os=os_access,
            )
        except (Exception, BaseException) as e:
            exec_error = self._wrap_exception(e)

        return self._build_result(
            start_time,
            sandbox_input,
            result,
            print_statements,
            os_access,
            file_tracker,
            exec_error,
            code,
        )

    # ── Async execution ─────────────────────────────────────────────────────

    async def run_async(
        self,
        code: str,
        max_workers: int | None = None,
        max_duration_sec: float | None = None,
        max_memory_mb: int | None = None,
        env_vars: dict[str, str] | None = None,
        external_functions: dict[str, Callable] | None = None,
        type_check: bool = False,
        type_check_stubs: str | None = None,
        dataclass_registry: list[type[Any]] | None = None,
        ast_tree: ast.Module | None = None,
        **kwargs: Any,
    ) -> SandboxExecution:
        """Execute Python code asynchronously in the Monty sandbox.

        Uses the Monty REPL's `feed_run_async` method, which does not
        support mount directories (only the OS access layer is used).

        TODO: Upstream Monty limitation — feed_run_async in
              pydantic_monty._monty.pyi accepts only `os` (AbstractOS),
              not `mount` (list[MountDir]). Until this is added, async
              execution cannot use directory mounts. Revisit when Monty
              updates its async execution API.

        Args:
            code: Python source code to execute.
            max_workers: Not used (kept for API compatibility).
            max_duration_sec: Override per-call time limit.
            max_memory_mb: Override per-call memory limit.
            env_vars: Environment variables to set in the sandbox.
            external_functions: Mapping of name to callable for injecting.
            type_check: Enable type checking.
            type_check_stubs: Type stub source for type checking.
            dataclass_registry: Dataclass types for the type checker.
            **kwargs: Additional named inputs injected into the sandbox.

        Returns:
            A `SandboxExecution` with the result.
        """
        sandbox_input = self._build_sandbox_input(
            code,
            max_duration_sec,
            max_memory_mb,
            env_vars,
            external_functions,
            type_check,
            type_check_stubs,
            dataclass_registry,
            kwargs,
        )
        start_time, file_tracker, repl, os_access, print_statements, capture_print = (
            self._prepare_execution(
                code,
                max_duration_sec,
                max_memory_mb,
                env_vars,
                type_check,
                type_check_stubs,
                dataclass_registry,
            )
        )

        exec_error = None
        result = None

        try:
            result = await repl.feed_run_async(
                code,
                inputs=kwargs if kwargs else None,
                external_functions=external_functions,
                print_callback=capture_print,
                os=os_access,
            )
        except (Exception, BaseException) as e:
            exec_error = self._wrap_exception(e)

        return self._build_result(
            start_time,
            sandbox_input,
            result,
            print_statements,
            os_access,
            file_tracker,
            exec_error,
            code,
        )

    # ── Helpers ──────────────────────────────────────────────────────────────

    def _is_valid_python(self, code: str) -> bool:
        """Check if a string is valid Python syntax.

        Args:
            code: Python source code to check.

        Returns:
            True if the code parses without errors.
        """
        try:
            ast.parse(code)
            return True
        except SyntaxError:
            return False

    def _wrap_exception(self, exc: Exception | BaseException) -> SandboxError:
        """Wrap a raw exception from the Monty REPL into a typed `SandboxError`.

        Converts `MontyRuntimeError` instances into the appropriate
        `SandboxTimeoutError`, `SandboxMemoryError`, or
        `SandboxRuntimeError` based on the error message. Detects
        read-only violations and wraps them as `SandboxPermissionError`.

        Args:
            exc: The exception raised by the Monty REPL.

        Returns:
            A typed `SandboxError` subclass.
        """
        msg = str(exc)
        traceback: str = ""
        if hasattr(exc, "traceback"):
            tb = getattr(exc, "traceback")
            traceback = str(tb()) if callable(tb) else str(tb)

        if self._readonly and is_readonly_error(msg):
            return SandboxPermissionError(
                "Write access denied: sandbox is in read-only mode. "
                "Call grant_write_access() to enable writes."
            )

        if isinstance(exc, pydantic_monty.MontyRuntimeError):
            if "TimeoutError" in msg:
                return SandboxTimeoutError(msg, traceback=traceback)
            if "MemoryError" in msg:
                current_limit = self.config.max_memory_mb
                msg = (
                    f"Memory limit exceeded (current limit: {current_limit}MB). "
                    + "Try increasing max_memory_mb.\n\n"
                    + msg
                )
                return SandboxMemoryError(msg, traceback=traceback)
            return SandboxRuntimeError(msg, traceback=traceback)

        if isinstance(exc, NotImplementedError):
            return SandboxNotSupportedError(msg, traceback=traceback)

        return SandboxError(msg, traceback=traceback)

    def _get_monty_resource_limits(
        self,
        max_duration_sec: float | None = None,
        max_memory_mb: int | None = None,
    ) -> pydantic_monty.ResourceLimits:
        """Build a `ResourceLimits` instance from config and optional overrides.

        Args:
            max_duration_sec: Per-call override for time limit.
            max_memory_mb: Per-call override for memory limit.

        Returns:
            A `pydantic_monty.ResourceLimits` with only non-`None` values set.
        """
        duration = (
            max_duration_sec
            if max_duration_sec is not None
            else self.config.max_duration_sec
        )
        memory = (
            max_memory_mb if max_memory_mb is not None else self.config.max_memory_mb
        )

        mapping = {
            "max_allocations": self.config.max_allocations,
            "max_duration_secs": duration,
            "max_memory": int(memory * 1024 * 1024) if memory is not None else None,
            "max_recursion_depth": self.config.max_recursion_depth,
        }
        return pydantic_monty.ResourceLimits(
            **{k: v for k, v in mapping.items() if v is not None}
        )

    def _create_execution_result(
        self,
        sandbox_input: SandboxInput,
        result: Any | None,
        stdout: list[str],
        memory_files: list[pydantic_monty.MemoryFile],
        file_changes: FileChanges | None,
        error: SandboxError | None,
        start_time: datetime.datetime,
        end_time: datetime.datetime,
        is_valid_python: bool,
    ) -> SandboxExecution:
        """Assemble a `SandboxExecution` from execution components.

        Args:
            sandbox_input: The input that was executed.
            result: The evaluated result value.
            stdout: List of captured stdout lines.
            memory_files: Files created or modified in memory.
            file_changes: Filesystem changes detected.
            error: Typed error if execution failed.
            start_time: Execution start timestamp.
            end_time: Execution end timestamp.
            is_valid_python: Whether the code was syntactically valid.

        Returns:
            A fully populated `SandboxExecution`.
        """
        result_stdout = "\n".join(stdout)
        errors = [error] if error else []
        duration = (end_time - start_time).total_seconds()

        exit_code = 0
        if error:
            exit_code = 1
            if isinstance(error, SandboxTimeoutError):
                exit_code = 124
            elif isinstance(error, SandboxMemoryError):
                exit_code = 137

        return SandboxExecution(
            stdout=result_stdout.strip(),
            stderr="",
            errors=errors if errors else None,
            files=memory_files if memory_files else None,
            rich_outputs=[],
            file_changes=file_changes,
            is_valid_python=is_valid_python,
            exit_code=exit_code,
            start_time=start_time,
            end_time=end_time,
            duration_sec=duration,
            timed_out=isinstance(error, SandboxTimeoutError),
            memory_limit_hit=isinstance(error, SandboxMemoryError),
            inputs=sandbox_input,
            result=result,
        )

    def _requires_async(
        self,
        code: str,
        external_functions: dict[str, Callable] | None = None,
        ast_tree: ast.Module | None = None,
    ) -> bool:
        """Check if code execution requires async mode.

        Async mode is required if any external function is a coroutine
        function or if the code contains async syntax (`sync def`
        `ait`async with`, `async for`).

        If an `ast_tree` is provided (e.g. from a previous compatibility
        check), it is used instead of re-parsing the code.

        Args:
            code: Python source code to check.
            external_functions: Optional mapping of injected callables.
            ast_tree: Pre-parsed AST (avoids re-parsing).

        Returns:
            True if execution should use the async path.
        """
        if external_functions:
            for func in external_functions.values():
                if inspect.iscoroutinefunction(func):
                    return True
        if ast_tree is None:
            try:
                ast_tree = ast.parse(code)
            except SyntaxError:
                return False
        for node in ast.walk(ast_tree):
            if isinstance(
                node, (ast.AsyncFunctionDef, ast.Await, ast.AsyncWith, ast.AsyncFor)
            ):
                return True
        return False
