"""Backyard: Fast Python sandboxes for AI agents.

Provides secure, stateful Python code execution via two backends:

  - **MontySandbox**: Lightweight, in-process sandbox using
    `pydantic-monty`. Zero-dependency Python-in-Python execution.
  - **ContainerSandbox**: Full-isolation container-based sandbox using
    Podman or Docker, with package installation via `uv`.

The unified `Sandbox` entrypoint auto-routes code to Monty for
compatible code and transparently upgrades to a container (Docker/Podman) when unsupported
features are detected (third-party imports, class definitions, etc.).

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
    SandboxConfig,
    SandboxExecution,
    SandboxInput,
    SandboxType,
)

__all__ = [
    "ContainerSandbox",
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
