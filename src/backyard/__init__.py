"""Backyard: Fast Python sandboxes for AI agents.

Provides secure, stateful Python code execution via two backends:

  - **MontySandbox**: Lightweight sandbox using `pydantic-monty`, a minimal, Rust-based
    Python interpreter.
  - **ContainerSandbox**: Container-based sandbox using Podman or Docker, with package
    installation via `uv`.

The unified `Sandbox` entrypoint auto-routes code to Monty for
compatible code and transparently converts to a container (Docker/Podman) when unsupported
features are detected (third-party imports, unsupported syntax, etc.).

Usage:
    >>> from backyard import Sandbox
    >>> with Sandbox() as sb:
    ...     result = sb.run("print('hello world')")
    ...     print(result.stdout)
    hello world
"""

from backyard.container_sandbox import ContainerSandbox
from backyard.errors import (
    SandboxError,
    SandboxMemoryError,
    SandboxNotSupportedError,
    SandboxPermissionError,
    SandboxRuntimeError,
    SandboxSyntaxError,
    SandboxTimeoutError,
)
from backyard.monty_sandbox import MontySandbox
from backyard.sandbox import Sandbox
from backyard.types import (
    FileChange,
    FileChanges,
    InstallResult,
    SandboxConfig,
    SandboxExecution,
    SandboxInput,
    SandboxType,
)

__all__ = [
    "ContainerSandbox",
    "FileChange",
    "FileChanges",
    "InstallResult",
    "MontySandbox",
    "Sandbox",
    "SandboxConfig",
    "SandboxError",
    "SandboxExecution",
    "SandboxInput",
    "SandboxMemoryError",
    "SandboxNotSupportedError",
    "SandboxPermissionError",
    "SandboxRuntimeError",
    "SandboxSyntaxError",
    "SandboxTimeoutError",
    "SandboxType",
]
