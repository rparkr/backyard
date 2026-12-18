"""Fast, lightweight Python sandbox using `pydantic-monty`.

`MontySandbox` provides lightweight, Python code execution using the `pydantic-monty`
library, a minimal, Rust-based Python interpreter. It supports workspace directory
mounts, resource limits, read-only mode, file change tracking, external function calling,
and optional type checking.

Key features:
  - No container overhead; startup times are extremely fast (usually <5ms)
  - Resource limits (time, memory, recursion depth)
  - Read-only mode with restricted filesystem access
  - File change tracking
  - External function calling (runs outside of the sandbox)
  - Optional type checking
"""

from __future__ import annotations

import ast
import datetime
import inspect
from pathlib import Path, PurePosixPath
from typing import Any, Callable, cast

import pydantic_monty
from pydantic_monty import (
    AsyncMonty,
    AsyncMontySession,
    MontyConversionError,
    MontyCrashedError,
    MontyRuntimeError,
    MontySyntaxError,
    MontyTypingError,
)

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
    SandboxConversionError,
    SandboxError,
    SandboxMemoryError,
    SandboxNotSupportedError,
    SandboxPermissionError,
    SandboxRuntimeError,
    SandboxSyntaxError,
    SandboxTimeoutError,
    SandboxTypeCheckError,
)
from backyard.types import (
    FileChanges,
    SandboxConfig,
    SandboxExecution,
    SandboxInput,
)

logger = get_logger(__name__)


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

    def _get_entry(self, path: PurePosixPath, *, strict: bool = True) -> Any:
        """Look up a virtual-filesystem entry, treating an empty path as the root.

        Upstream `OSAccess._get_entry` unpacks `PurePosixPath(path).parts`,
        which is empty for `''` and `'.'` and raises `ValueError`. Those paths
        denote the filesystem root, so return the root directory's contents
        instead of failing.

        Args:
            path: The virtual path to look up.
            strict: Passed through to the upstream lookup.

        Returns:
            The tree node or file at `path`, or `None` when it does not exist.
        """
        if not PurePosixPath(path).parts:
            return self._tree["/"]
        return super()._get_entry(path, strict=strict)

    def dispatch(
        self,
        function_name: pydantic_monty.OsFunction,
        args: tuple[Any, ...],
        kwargs: dict[str, Any] | None = None,
        *,
        is_async: bool = False,
    ) -> Any:
        """Intercept filesystem operations to enforce read-only mode and ignore rules.

        Args:
            function_name: The name of the filesystem operation (e.g. `"write"`).
            args: Positional arguments to the operation.
            kwargs: Keyword arguments to the operation.
            is_async: Whether the caller can await a coroutine answer.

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
        return super().dispatch(function_name, args, kwargs, is_async=is_async)


_MAX_CAPTURED_STDOUT_CHARS = 10 * 1024 * 1024
"""Cap on captured stdout per execution (matches Monty's collector default)."""


_SENTINEL = object()


class MontySandbox:
    """Python sandbox using the `pydantic-monty` subprocess session.

    Executes Python code in an isolated session backed by a Monty subprocess
    worker, with configurable resource limits. Supports workspace directory
    mounts, file change tracking, external function calling, and read-only mode.

    Uses an `AsyncMonty` subprocess pool internally; the pool enters at init,
    and a session is checked out lazily on first execution. Both the sync
    `run()` and async `run_async()` methods use the same `AsyncMontySession`.

    Attributes:
        config: The `SandboxConfig` used to initialize this sandbox.
        workspace_dirs: Directories mounted into the sandbox.
        input_files: Individual files mounted into the sandbox.
    """

    def __init__(
        self,
        max_duration_sec: float | None = 10.0,
        max_memory_mb: int | None = 64,
        max_recursion_depth: int | None = 1_000,
        workspace: list[Path | str] | None = None,
        readonly: bool = False,
    ) -> None:
        """Initialize a Monty sandbox.

        Args:
            max_duration_sec: Maximum execution time per call in seconds.
                Defaults to 10.0.
            max_memory_mb: Maximum memory in MB. Defaults to 64.
            max_recursion_depth: Maximum recursion depth. Defaults to 1000.
            workspace: Directories and files to mount into the sandbox.
            readonly: Start in read-only mode.

        Example:
            >>> sb = MontySandbox(max_memory_mb=128)
            >>> result = sb.run("x = [1, 2, 3]; sum(x)")
            >>> result.result
            6
        """
        self.config = SandboxConfig(
            max_duration_sec=max_duration_sec,
            max_memory_mb=max_memory_mb,
            max_recursion_depth=max_recursion_depth,
            workspace=workspace,
        )

        self._pool: AsyncMonty | None = None
        self._session: AsyncMontySession | None = None
        self._pool_is_entered: bool = False
        self._readonly = readonly

        # `MountDir` opens a host-directory handle at construction, so mounts
        # are built once, reused across feeds, and rebuilt only when the
        # read-only mode (fixed at construction) changes.
        self._mounts: list[pydantic_monty.MountDir] | None = None
        self._mounts_readonly: bool | None = None

        dirs, input_files = split_workspace_paths(workspace or [])
        self.workspace_dirs: list[Path] = dirs
        self.input_files: list[Path] = input_files

        self._session_last_max_memory_mb: int | None | object = _SENTINEL
        self._session_last_max_recursion_depth: int | None | object = _SENTINEL
        self._session_last_max_duration_sec: float | None | object = _SENTINEL
        self._session_type_check: bool = False
        self._session_type_check_stubs: str | None = None
        self._session_needs_cwd: bool = True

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
        self._close_mounts()

    def __repr__(self) -> str:
        return (
            f"MontySandbox("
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
        if value != self._readonly:
            self._readonly = value
            self._close_mounts()

    def grant_write_access(self) -> None:
        """Switch to read-write mode, allowing filesystem modifications."""
        self.readonly = False

    def revoke_write_access(self) -> None:
        """Switch to read-only mode, blocking filesystem modifications."""
        self.readonly = True

    def clear(self) -> None:
        """Reset the session, discarding all execution state.

        The subprocess pool stays alive so the next execution is fast;
        use `close()` to shut down the pool entirely.
        """
        run_sync(self._close_session_async())

    def close(self) -> None:
        """Close the session and shut down the subprocess pool."""
        run_sync(self._close_all_async())

    async def close_async(self) -> None:
        """Async version of `close()`."""
        await self._close_all_async()

    async def _close_session_async(self) -> None:
        session = self._session
        if session is not None:
            try:
                await session.__aexit__(None, None, None)
            except Exception:
                pass
            self._session = None
        self._session_needs_cwd = True

    async def _close_all_async(self) -> None:
        await self._close_session_async()
        self._close_mounts()
        pool = self._pool
        if pool is not None and self._pool_is_entered:
            try:
                await pool.__aexit__(None, None, None)
            except Exception:
                pass
            self._pool = None
            self._pool_is_entered = False

    async def _enter_pool_async(self) -> AsyncMonty:
        if self._pool is None:
            # No pool-level `request_timeout`: exceeding it kills the worker.
            # Feed duration is enforced inside the sandbox via
            # `max_feed_duration_secs`, which raises a catchable
            # `TimeoutError` and leaves the session recoverable by discard.
            self._pool = AsyncMonty(
                min_processes=1,
            )
        pool = self._pool
        if not self._pool_is_entered:
            await pool.__aenter__()
            self._pool_is_entered = True
        return pool

    async def _get_session_async(
        self,
        max_duration_sec: float | None = None,
        max_memory_mb: int | None = None,
        type_check: bool = False,
        type_check_stubs: str | None = None,
    ) -> AsyncMontySession:
        """Get or create a Monty session, applying per-call limits.

        The session is checked out from a Monty subprocess pool. Resource
        limits are fixed at checkout time, so a per-call override requires a
        fresh checkout. When only limits change, the current session is
        dumped and restored into the new checkout so globals and definitions
        survive without re-executing code (and its host side effects).
        Type-check changes start a fresh session, because the type checker's
        accumulated context is not part of the dump.

        Args:
            max_duration_sec: Override per-call feed duration limit.
            max_memory_mb: Override per-call memory limit.
            type_check: Enable type checking.
            type_check_stubs: Type stub source for type checking.

        Returns:
            A configured `AsyncMontySession` instance.
        """
        pool = await self._enter_pool_async()

        duration = (
            max_duration_sec
            if max_duration_sec is not None
            else self.config.max_duration_sec
        )
        memory = (
            max_memory_mb if max_memory_mb is not None else self.config.max_memory_mb
        )
        memory_bytes = int(memory * 1024 * 1024) if memory is not None else None

        recursion = self.config.max_recursion_depth

        limits_changed = self._session is not None and (
            memory_bytes != self._session_last_max_memory_mb
            or recursion != self._session_last_max_recursion_depth
            or duration != self._session_last_max_duration_sec
        )
        type_changed = self._session is not None and (
            type_check != self._session_type_check
            or type_check_stubs != self._session_type_check_stubs
        )

        if self._session is not None and not limits_changed and not type_changed:
            return self._session

        state: bytes | None = None
        if self._session is not None and limits_changed and not type_changed:
            try:
                state = await self._session.dump()
            except Exception:
                # A dump can fail for an unhealthy session; fall back to a
                # fresh session rather than keeping the old one.
                state = None

        await self._close_session_async()

        limits = self._get_monty_resource_limits(
            max_duration_sec=max_duration_sec,
            max_memory_mb=max_memory_mb,
        )
        session = pool.checkout(
            limits=limits,
            type_check=type_check,
            type_check_stubs=type_check_stubs,
        )
        self._session = await session.__aenter__()
        if state is not None:
            try:
                await self._session.load_session(state)
            except Exception:
                pass
        self._session_type_check = type_check
        self._session_type_check_stubs = type_check_stubs
        self._session_last_max_memory_mb = memory_bytes
        self._session_last_max_recursion_depth = recursion
        self._session_last_max_duration_sec = duration
        self._session_needs_cwd = True

        return self._session

    def _get_mounts(self) -> list[pydantic_monty.MountDir]:
        """Return cached mounts for the current workspace and read-only mode.

        `MountDir` opens the host directory at construction and is designed
        to be built once and reused across feeds; rebuilding per run wastes
        a file-descriptor open and risks overlapping-mount errors. Mounts
        are rebuilt only when the read-only mode changes, because `mode` is
        fixed at construction time.

        Returns:
            A list of `pydantic_monty.MountDir` objects mapping host
            directories to `/sandbox/<dir_name>` in the sandbox.
        """
        if self._mounts is not None and self._mounts_readonly == self._readonly:
            return self._mounts

        self._close_mounts()
        mode = "read-only" if self._readonly else "read-write"
        mounts: list[pydantic_monty.MountDir] = []
        for d in self.workspace_dirs:
            if d.exists() and d.is_dir():
                mounts.append(
                    pydantic_monty.MountDir(
                        host_path=d,
                        virtual_path=f"/sandbox/{d.name}",
                        mode=mode,
                    )
                )
        self._mounts = mounts
        self._mounts_readonly = self._readonly
        return mounts

    def _close_mounts(self) -> None:
        """Close and forget any cached mounts, releasing host directory handles."""
        for mount in self._mounts or []:
            try:
                mount.close()
            except Exception:
                pass
        self._mounts = None
        self._mounts_readonly = None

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

        # Input files live directly under `/sandbox`, matching the container
        # backend's layout. `root_dir` is only the base for relative
        # memory-file paths at construction; it does not set the sandbox
        # working directory (see the explicit `cwd=` passed to `feed_run`).
        root_dir = "/sandbox"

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
        kwargs: dict[str, Any],
    ) -> SandboxInput:
        return SandboxInput(
            code=code,
            env_vars=env_vars,
            external_functions=external_functions,
            inputs=kwargs,
            type_check=type_check,
            type_check_stubs=type_check_stubs,
            max_duration_sec=max_duration_sec,
            max_memory_mb=max_memory_mb,
        )

    async def _prepare_execution_async(
        self,
        code: str,
        max_duration_sec: float | None,
        max_memory_mb: int | None,
        env_vars: dict[str, str] | None,
        type_check: bool,
        type_check_stubs: str | None,
    ):
        """Set up common execution environment.

        Returns:
            Tuple of (start_time, file_tracker, session, os_access, print_statements, capture_print_fn).
        """
        start_time = datetime.datetime.now(datetime.timezone.utc)
        file_tracker = FileChangesTracker(self.workspace_dirs)
        session = await self._get_session_async(
            max_duration_sec=max_duration_sec,
            max_memory_mb=max_memory_mb,
            type_check=type_check,
            type_check_stubs=type_check_stubs,
        )
        os_access = self._setup_os_access(env_vars)
        print_statements: list[str] = []
        captured_chars = 0

        def capture_print(output_type: str, s: str) -> None:
            nonlocal captured_chars
            if output_type != "stdout" or not s.strip():
                return
            # Bound host-side memory: untrusted code can print far more than
            # its sandbox heap allows. Truncate at the cap (the same 10 MiB
            # budget Monty's collectors and the container relay use) instead
            # of dropping whole chunks, so one huge chunk cannot overshoot.
            remaining = _MAX_CAPTURED_STDOUT_CHARS - captured_chars
            if remaining <= 0:
                return
            text = s if len(s) <= remaining else s[:remaining]
            captured_chars += len(text)
            print_statements.append(text.rstrip("\n"))

        return (
            start_time,
            file_tracker,
            session,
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
        max_duration_sec: float | None = None,
        max_memory_mb: int | None = None,
        env_vars: dict[str, str] | None = None,
        external_functions: dict[str, Callable] | None = None,
        type_check: bool = False,
        type_check_stubs: str | None = None,
        ast_tree: ast.Module | None = None,
        **kwargs: Any,
    ) -> SandboxExecution:
        """Execute Python code synchronously in the Monty sandbox.

        Always delegates to `run_async` via the background event loop.
        From an async context, prefer calling `run_async()` directly to
        avoid blocking the event loop.

        Per-call `max_duration_sec` is enforced inside Monty via
        `max_feed_duration_secs`. Changing it dumps and reloads the session
        with the new limit, so globals and definitions persist.

        Args:
            code: Python source code to execute.
            max_duration_sec: Override the per-call feed duration limit.
            max_memory_mb: Override per-call memory limit.
            env_vars: Environment variables to set in the sandbox.
            external_functions: Mapping of name to callable for injecting
                into the sandbox namespace.
            type_check: Enable type checking.
            type_check_stubs: Type stub source for type checking.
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
        return run_sync(
            self.run_async(
                code,
                max_duration_sec=max_duration_sec,
                max_memory_mb=max_memory_mb,
                env_vars=env_vars,
                external_functions=external_functions,
                type_check=type_check,
                type_check_stubs=type_check_stubs,
                ast_tree=ast_tree,
                **kwargs,
            )
        )

    # ── Async execution ─────────────────────────────────────────────────────

    async def run_async(
        self,
        code: str,
        max_duration_sec: float | None = None,
        max_memory_mb: int | None = None,
        env_vars: dict[str, str] | None = None,
        external_functions: dict[str, Callable] | None = None,
        type_check: bool = False,
        type_check_stubs: str | None = None,
        ast_tree: ast.Module | None = None,
        **kwargs: Any,
    ) -> SandboxExecution:
        """Execute Python code asynchronously in the Monty sandbox.

        Uses `AsyncMontySession.feed_run` which supports mount
        directories and OS access layers.

        Per-call `max_duration_sec` is enforced inside Monty via
        `max_feed_duration_secs`. Changing it dumps and reloads the session
        with the new limit, so globals and definitions persist.

        Args:
            code: Python source code to execute.
            max_duration_sec: Override the per-call feed duration limit.
            max_memory_mb: Override per-call memory limit.
            env_vars: Environment variables to set in the sandbox.
            external_functions: Mapping of name to callable for injecting.
            type_check: Enable type checking.
            type_check_stubs: Type stub source for type checking.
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
            kwargs,
        )
        (
            start_time,
            file_tracker,
            session,
            os_access,
            print_statements,
            capture_print,
        ) = await self._prepare_execution_async(
            code,
            max_duration_sec,
            max_memory_mb,
            env_vars,
            type_check,
            type_check_stubs,
        )
        mounts = self._get_mounts()

        # `cwd` is set explicitly on the first feed of a session and then
        # persists (including any `os.chdir()` in sandboxed code), matching
        # REPL semantics and the container backend's `--workdir`. Monty's
        # own default is the first mount's virtual path, or `/`.
        cwd: str | None = None
        if self._session_needs_cwd:
            if mounts:
                cwd = mounts[0].virtual_path
            elif os_access.files:
                cwd = "/sandbox"
            else:
                cwd = "/"
            self._session_needs_cwd = False

        exec_error = None
        result = None

        try:
            result = await session.feed_run(
                code,
                inputs=kwargs if kwargs else None,
                external_lookup=external_functions,
                print_callback=capture_print,
                mount=mounts,
                cwd=cwd,
                os=os_access,
            )
        except (Exception, BaseException) as e:
            exec_error = self._wrap_exception(e)
            # A time or memory limit stops the sandbox mid-operation and
            # leaves no guarantees about its heap, and a crashed worker has
            # no session to reuse. Discard the session so the next call
            # checks out a fresh one instead of feeding a corrupt one.
            if isinstance(
                exec_error,
                (SandboxTimeoutError, SandboxMemoryError),
            ) or isinstance(e, MontyCrashedError):
                await self._close_session_async()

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
        """Wrap a raw exception from the Monty session into a typed `SandboxError`.

        Converts `MontySyntaxError`, `MontyTypingError`, `MontyRuntimeError`,
        `MontyCrashedError`, and `MontyConversionError` instances into the
        appropriate `SandboxError` subclass. Classification uses the typed
        inner exception from `MontyError.exception()` rather than matching
        error-message strings. Detects read-only violations and wraps them
        as `SandboxPermissionError`.

        Args:
            exc: The exception raised by the Monty session.

        Returns:
            A typed `SandboxError` subclass.
        """
        msg = str(exc)
        traceback = self._display_traceback(exc)
        inner = self._inner_exception(exc)

        if self._readonly and (
            isinstance(inner, PermissionError) or is_readonly_error(msg)
        ):
            return SandboxPermissionError(
                "Write access denied: sandbox is in read-only mode. "
                "Call grant_write_access() to enable writes.",
                traceback=traceback,
            )

        if isinstance(exc, MontyCrashedError):
            if exc.timed_out:
                return SandboxTimeoutError(
                    f"Execution timed out (current limit: {self.config.max_duration_sec}s). "
                    "Try increasing max_duration_sec.",
                    traceback=traceback,
                )
            msg = f"Worker process crashed (exit status: {exc.exit_status}). " + (
                f"Details: {msg}" if msg else "No additional details."
            )
            return SandboxRuntimeError(msg, traceback=traceback)

        if isinstance(exc, MontySyntaxError):
            return SandboxSyntaxError(msg, traceback=traceback)

        if isinstance(exc, MontyTypingError):
            return SandboxTypeCheckError(msg, traceback=traceback)

        if isinstance(inner, TimeoutError):
            return SandboxTimeoutError(msg, traceback=traceback)

        if isinstance(inner, MemoryError):
            current_limit = self.config.max_memory_mb
            msg = (
                f"Memory limit exceeded (current limit: {current_limit}MB). "
                + "Try increasing max_memory_mb.\n\n"
                + msg
            )
            return SandboxMemoryError(msg, traceback=traceback)

        if isinstance(exc, MontyRuntimeError):
            return SandboxRuntimeError(msg, traceback=traceback)

        if isinstance(exc, MontyConversionError):
            return SandboxConversionError(
                f"Value conversion error: {msg}", traceback=traceback
            )

        if isinstance(exc, NotImplementedError):
            return SandboxNotSupportedError(msg, traceback=traceback)

        return SandboxError(msg, traceback=traceback)

    @staticmethod
    def _inner_exception(exc: Exception | BaseException) -> BaseException | None:
        """Return the typed exception Monty wrapped, or `None` when unavailable.

        Args:
            exc: The exception raised by the Monty session.

        Returns:
            The inner exception instance, or `None`.
        """
        if not isinstance(exc, pydantic_monty.MontyError):
            return None
        try:
            return exc.exception()
        except Exception:
            return None

    @staticmethod
    def _display_traceback(exc: Exception | BaseException) -> str:
        """Render a Monty error's traceback, falling back to an empty string.

        Args:
            exc: The exception raised by the Monty session.

        Returns:
            The rendered traceback text, or an empty string.
        """
        display = getattr(exc, "display", None)
        if callable(display):
            try:
                if isinstance(exc, MontyTypingError):
                    return display()
                return display("traceback")
            except Exception:
                pass
        return ""

    def _get_monty_resource_limits(
        self,
        max_duration_sec: float | None = None,
        max_memory_mb: int | None = None,
    ) -> pydantic_monty.ResourceLimits:
        """Build a `ResourceLimits` instance from config and optional overrides.

        `max_feed_duration_secs` is enforced inside the sandbox, so exceeding
        it raises `TimeoutError` in sandboxed code instead of killing the
        worker process. It is a per-feed budget that restarts on every feed,
        never a cumulative session budget, so replaying history cannot
        starve later executions.

        Args:
            max_duration_sec: Per-call override for the feed duration limit.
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
            "max_feed_duration_secs": duration,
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
