"""Sandbox error types."""

from __future__ import annotations


class SandboxError(Exception):
    """Base class for exceptions raised during sandbox execution."""

    def __init__(self, message: str, traceback: str | None = None):
        super().__init__(message)
        self.message = message
        self.traceback = traceback


class SandboxTimeoutError(SandboxError):
    """Raised when code execution exceeds the time limit."""

    pass


class SandboxMemoryError(SandboxError):
    """Raised when code execution exceeds the memory limit."""

    pass


class SandboxSyntaxError(SandboxError):
    """Raised when the code has syntax errors."""

    pass


class SandboxRuntimeError(SandboxError):
    """Raised when an error occurs during code execution."""

    pass


class SandboxTypeCheckError(SandboxError):
    """Raised when static type checking rejects sandboxed code."""

    pass


class SandboxConversionError(SandboxError):
    """Raised when a host value cannot cross the sandbox boundary.

    This typically means an unsupported object (such as a plain dataclass or
    Pydantic model instance) was passed as an input or returned from an
    external function without an explicit `ClassInstance` wrapper.
    """

    pass


class SandboxNotSupportedError(SandboxError):
    """Raised when code uses features not supported by the sandbox (e.g., Monty)."""

    pass


class SandboxPermissionError(SandboxError):
    """Raised when a write/delete/modify operation is denied due to read-only mode."""

    pass
