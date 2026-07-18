"""Types for sandbox execution."""

from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:
    from pydantic_monty import MemoryFile

from backyard.errors import SandboxError


class SandboxType(StrEnum):
    """Represent the type of sandbox used for code execution."""

    CONTAINER = "container"
    MONTY = "monty"
    AUTO = "auto"

    def __repr__(self) -> str:
        return f"SandboxType.{self.name}"

    def __str__(self) -> str:
        return self.value


@dataclass
class SandboxConfig:
    """Configuration for the sandbox environment.

    Attributes:
        max_duration_sec: Maximum time to run the code in seconds.
            Defaults to 10.0.
        max_memory_mb: Maximum memory (in MB) to allow for the sandbox.
            Defaults to 128.
        max_cpus: Maximum number of CPUs to use.
            Applies to `ContainerSandbox` only.
        enable_network: Whether to enable network access.
            Applies to `ContainerSandbox` only.
        enable_package_cache: Whether to use a cache on the host machine for downloaded
            dependencies. Applies to `ContainerSandbox` only.
        tmpfs_size_mb: Size in MB of the in-memory temporary filesystem mounted at
            `/tmp` inside the container. Defaults to 16. Set to 0 to disable.
            Applies to `ContainerSandbox` only.
        image_name: Name of the container image to use.
            Applies to `ContainerSandbox` only.
        max_allocations: Maximum number of heap allocations.
            Applies to `MontySandbox` only.
        max_recursion_depth: Maximum depth of recursion allowed for sandboxed code.
            Applies to `MontySandbox` only.
    """

    max_duration_sec: float | None = 10.0
    max_memory_mb: int | None = 128

    # Container settings only
    max_cpus: float | None = 1.0
    enable_network: bool | None = False
    enable_package_cache: bool | None = False
    tmpfs_size_mb: int = 16
    image_name: str | None = None

    # Monty settings only
    max_allocations: int | None = None
    max_recursion_depth: int | None = 1_000

    # Project settings
    workspace: list[Path | str] | None = None
    track_file_changes: bool = False


@dataclass
class SandboxInput:
    """Input for sandboxed code execution.

    Attributes:
        code: The code to execute in the sandbox.
        env_vars: The environment variables to make available in the sandbox.
        input_files: The input files to make available in the sandbox. All files will
            be relative to the sandbox's working directory, which is `/sandbox`.
        dependencies: The PyPI packages to install in the sandbox.
            Applies to `ContainerSandbox` only.
        external_functions: A dictionary of external functions to make available in the sandbox.
            Applies to `MontySandbox` only.
        inputs: A dictionary of input variables to make available in the sandbox. These
            are name-value pairs like {"x": 1, "y": 2, "z": [1, 2, 3]}.
            Applies to `MontySandbox` only.
        type_check: Whether to perform type checking on the code.
            Applies to `MontySandbox` only.
        type_check_stubs: The type stubs to use for type checking code and external
            functions.
            Applies to `MontySandbox` only.
        dataclass_registry: A list of dataclasses to register with the type checker.
            Applies to `MontySandbox` only.
        max_duration_sec: Override the sandbox's default max duration for this execution.
        max_memory_mb: Override the sandbox's default max memory for this execution.
    """

    code: str
    env_vars: dict[str, str] | None = None
    input_files: list[Path] | None = None

    # Container-specific
    dependencies: list[str] | None = None

    # Monty-specific
    external_functions: dict[str, Callable] | None = None
    inputs: dict[str, Any] | None = None
    type_check: bool = False
    type_check_stubs: str | None = None
    dataclass_registry: list[type[Any]] | None = None

    # Per-call overrides
    max_duration_sec: float | None = None
    max_memory_mb: int | None = None


@dataclass
class RichOutput:
    """Represent rich media output (images, plots, HTML) from the sandbox."""

    mime_type: str
    content: str | bytes  # Raw text or base64 encoded bytes


@dataclass
class FileChanges:
    """Track files that were created, modified, or deleted during execution."""

    added: list[Path] = field(default_factory=list)
    modified: list[Path] = field(default_factory=list)
    deleted: list[Path] = field(default_factory=list)


@dataclass
class SandboxExecution:
    """Results of code execution in the sandbox.

    Attributes:
        stdout: The standard output (e.g., print statements) during code execution.
        stderr: The standard error during code execution.
        success: Whether the code execution was successful.
        failed: Whether the code execution failed (i.e., had a non-zero exit code,
            timed out, hit memory limit, or had runtime errors).
        errors: A list of errors that occurred during code execution.
        exception_info: Information about the exception if the execution failed.
            Only present when `failed` is True.
        files: A list of MemoryFile objects representing files created or modified
            during execution. Applies to `MontySandbox` only.
        rich_outputs: A list of RichOutput objects representing generated visual assets.
        file_changes: Details of files created, modified, or deleted.
        is_valid_python: Whether the code is valid Python syntax.
        exit_code: The exit code of the code execution.
        start_time: Timestamp in UTC when execution started.
        end_time: Timestamp in UTC when execution completed.
        duration_sec: How long the code execution took in seconds.
        timed_out: Whether the code execution timed out.
        memory_limit_hit: Whether the code exceeded the memory limit.
        inputs: The inputs to the code execution.
        result: The final result of the code execution, if any.
    """

    stdout: str
    stderr: str
    errors: list[SandboxError] | None = None
    files: list[MemoryFile] | None = None
    rich_outputs: list[RichOutput] | None = None
    file_changes: FileChanges | None = None
    is_valid_python: bool = True
    exit_code: int = 0
    start_time: datetime.datetime = field(
        default_factory=lambda: datetime.datetime.now(datetime.timezone.utc)
    )
    end_time: datetime.datetime = field(
        default_factory=lambda: datetime.datetime.now(datetime.timezone.utc)
    )
    duration_sec: float = 0.0
    timed_out: bool = False
    memory_limit_hit: bool = False
    inputs: SandboxInput | None = None
    result: Any | None = None

    @property
    def success(self) -> bool:
        """Return True if the code execution was successful."""
        return (
            self.exit_code == 0
            and not self.timed_out
            and not self.memory_limit_hit
            and not self.errors
            and self.is_valid_python
        )

    @property
    def failed(self) -> bool:
        """Return True if the code execution failed."""
        return not self.success
