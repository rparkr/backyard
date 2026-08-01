"""Unix socket daemon for stateful Python execution in a containerized sandbox.

Mimics the functionality of IPython's InteractiveShell with a zero-dependency
implementation using Python's built-in `ast`, `compile`, `exec`, and `eval`.

Uses a Unix socket to receive JSON requests and send JSON responses, avoiding HTTP
so that the container can run without network access.

Protocol
--------
Each request is a single JSON object followed by `\\n`. Supported request types:

- `{"type": "ping"}` — health check
- `{"type": "reset"}` — reset shell state
- `{"code": "...", "env_vars": {...}, "inputs": {...}}` — execute code
- `{"packages": ["numpy"]}` — install PyPI packages via `uv pip install`

Usage:
    >>> python -m backyard.daemon --socket /tmp/sandbox.sock
"""

from __future__ import annotations

import argparse
import ast
import io
import json
import os
import re
import socketserver
import subprocess
import textwrap
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from typing import Any

# Regex to match ANSI escape sequences for stripping from error messages, since
# the messages will be stored as plain text rather than rendered as colored output in a
# terminal.
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def _strip_ansi(text: str) -> str:
    """Remove ANSI escape sequences from a string.

    Args:
        text: A string that may contain ANSI escape codes.

    Returns:
        The input string with all ANSI sequences removed.
    """
    return _ANSI_RE.sub("", text)


def _format_error(exc: BaseException) -> str:
    """Format an exception as `TypeName: message`.

    Strips ANSI codes from the message.

    Args:
        exc: The exception to format.

    Returns:
        A string like `"ValueError: invalid literal"`.
    """
    msg = _strip_ansi(str(exc) or "")
    return f"{type(exc).__name__}: {msg}"


class _IncompleteInputError(SyntaxError):
    """Raised when partial code is submitted without a complete body.

    For example, a bare `try:` without an `except` block triggers this
    error rather than a generic `SyntaxError`, allowing the caller to
    distinguish between malformed code and incomplete input.
    """


class ShellResult:
    """Result of executing a single code block in `SandboxShell`.

    Attributes:
        success: Whether execution completed without errors.
        result: The evaluated result of the last expression, if any.
        stdout: Text captured from standard output during execution.
        stderr: Text captured from standard error during execution.
        error_before_exec: Exception raised during parsing (e.g. `SyntaxError`).
        error_in_exec: Exception raised during execution (e.g. `RuntimeError`).
    """

    __slots__ = (
        "success",
        "result",
        "stdout",
        "stderr",
        "error_before_exec",
        "error_in_exec",
    )

    def __init__(
        self,
        success: bool,
        result: Any = None,
        stdout: str = "",
        stderr: str = "",
        error_before_exec: BaseException | None = None,
        error_in_exec: BaseException | None = None,
    ):
        self.success = success
        self.result = result
        self.stdout = stdout
        self.stderr = stderr
        self.error_before_exec = error_before_exec
        self.error_in_exec = error_in_exec


class SandboxShell:
    """Zero-dependency stateful Python shell.

    Provides stateful execution (variables persist across `run_code` calls),
    result capture, stdout/stderr separation, and incomplete-input detection
    using Python stdlib only.

    This is a replacement for IPython's `InteractiveShell` that avoids pulling
    in ~55 MB of unnecessary dependencies (jedi, pygments, prompt_toolkit,
    pexpect, psutil, etc.) in the container sandbox image.

    Attributes:
        user_ns: The user namespace dict for variables defined in executed code.
        user_global_ns: The global namespace dict shared across all executions.
    """

    def __init__(self) -> None:
        # The namespace dictionaries maintain state across code executions.
        self.user_ns: dict[str, Any] = {}
        self.user_global_ns: dict[str, Any] = {}

    @staticmethod
    def _get_last_expr_value(tree: ast.Module) -> ast.expr | None:
        """Return the value node of the last statement if it is an expression, else None."""
        if tree.body and isinstance(tree.body[-1], ast.Expr):
            return tree.body[-1].value
        return None

    @staticmethod
    def _exec_statement(stmt: ast.stmt, user_global_ns: dict, user_ns: dict) -> None:
        """Compile and exec a single AST statement in the given namespaces."""
        exec(
            compile(
                ast.Module(body=[stmt], type_ignores=[]),
                filename="<code-block>",
                mode="exec",
            ),
            user_global_ns,
            user_ns,
        )

    def run_code(self, code: str) -> ShellResult:
        """Execute Python code in the shell's persistent namespace.

        Parses the code with `ast.parse`, separates the last expression
        (which gets `eval`'d for result capture) from preceding statements
        (which get `exec`'d), and captures stdout/stderr separately.

        Args:
            code: The Python source code to execute.

        Returns:
            A `ShellResult` with the execution outcome, captured
            output, and any errors encountered.

        Example:
            >>> shell = SandboxShell()
            >>> result = shell.run_code("x = 1\\nx + 2")
            >>> result.success
            True
            >>> result.result
            3
        """
        if not code.strip():
            return ShellResult(success=True)

        stdout_buf = io.StringIO()
        stderr_buf = io.StringIO()

        error_before_exec: BaseException | None = None
        error_in_exec: BaseException | None = None
        result: Any = None

        with redirect_stdout(stdout_buf), redirect_stderr(stderr_buf):
            try:
                tree = ast.parse(code, mode="exec")
            except SyntaxError as e:
                error_before_exec = _classify_syntax_error(e)
                return ShellResult(
                    success=False,
                    error_before_exec=error_before_exec,
                    stdout=stdout_buf.getvalue(),
                    stderr=stderr_buf.getvalue(),
                )

            try:
                last_expr_value = self._get_last_expr_value(tree)
                stmts = tree.body[:-1] if last_expr_value else tree.body

                for stmt in stmts:
                    self._exec_statement(stmt, self.user_global_ns, self.user_ns)

                if last_expr_value:
                    result = eval(
                        compile(
                            ast.Expression(last_expr_value),
                            "<code-block>",
                            "eval",
                        ),
                        self.user_global_ns,
                        self.user_ns,
                    )
            except Exception as e:
                error_in_exec = e

        return ShellResult(
            success=error_before_exec is None and error_in_exec is None,
            result=result,
            stdout=stdout_buf.getvalue(),
            stderr=stderr_buf.getvalue(),
            error_before_exec=error_before_exec,
            error_in_exec=error_in_exec,
        )

    def reset(self) -> None:
        """Clear both user and global namespaces, resetting shell state."""
        self.user_ns.clear()
        self.user_global_ns.clear()


def _classify_syntax_error(exc: SyntaxError) -> BaseException:
    """Classify a `SyntaxError` as either incomplete input or a real error.

    `SyntaxError` instances caused by unexpected EOF or missing indented blocks
    are treated as `_IncompleteInputError`; all others pass through as-is.

    This is the same approach used by IPython and Python's own
    `code.InteractiveInterpreter` — the specific messages ("unexpected EOF
    while parsing", "expected an indented block") are a stable part of
    CPython's behavior and indicate the user likely intends to provide more
    code rather than having written invalid syntax.

    TODO: confirm this is stable across all supported Python versions, since
    the error message strings might change in future releases.

    Args:
        exc: The `SyntaxError` to classify.

    Returns:
        An `_IncompleteInputError` if the error suggests incomplete code,
        or the original `SyntaxError` otherwise.
    """
    msg = exc.msg.lower()
    if "unexpected eof" in msg or "expected an indented block" in msg:
        return _IncompleteInputError(str(exc))
    return exc


shell = SandboxShell()


class DaemonHandler(socketserver.StreamRequestHandler):
    """Handle JSON-line messages over a Unix socket.

    Dispatches incoming requests to the appropriate handler based on the
    JSON payload contents:
      - `{"type": "ping"}` → responds with success
      - `{"type": "reset"}` → resets the shell state
      - `{"code": "..."}` → executes code in the shell
      - `{"packages": ["..."]}` → installs PyPI packages
    """

    def _write_json(self, obj: dict[str, Any]) -> None:
        """Write a JSON response followed by a newline to the socket.

        Args:
            obj: A JSON-serializable dict to send as the response.
        """
        self.wfile.write(json.dumps(obj).encode("utf-8") + b"\n")

    def handle(self) -> None:
        """Read one JSON request from the socket and dispatch it.

        Parses a single line of input as JSON, then routes to the
        appropriate `_handle_*` method based on the payload content.
        """
        raw = self.rfile.readline()
        if not raw:
            return
        try:
            data = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            self._write_json({"success": False, "error": "Invalid JSON"})
            return

        if data.get("type") == "ping":
            self._write_json({"success": True})
            return

        if data.get("type") == "reset":
            self._handle_reset()
        elif "code" in data:
            self._handle_execute(data)
        elif "packages" in data:
            self._handle_install(data)
        else:
            self._write_json({"success": False, "error": "Unknown request"})

    @staticmethod
    def _serialize_result(result: Any) -> Any:
        """Serialize a result value using duck typing, falling back to repr.

        Checks for common serialization methods on the result object:
        `.to_json()`, `.write_json()`, `.as_json()`, `.json()`.
        Falls back to `json.dumps`, then `repr()`.

        Args:
            result: The object to serialize.

        Returns:
            A JSON-serializable value or string representation.
        """
        for method_name in ("to_json", "write_json", "as_json", "json"):
            method = getattr(result, method_name, None)
            if callable(method):
                try:
                    return method()
                except Exception:
                    pass

        try:
            return json.loads(json.dumps(result))
        except Exception:
            return repr(result)

    def _write_truncated(self, response: dict[str, Any]) -> None:
        """Write a response dict, truncating large values if needed.

        Args:
            response: The response dict to serialize and write.
        """
        max_bytes = getattr(self, "_max_output_bytes", 10 * 1024 * 1024)
        try:
            serialized = json.dumps(response)
            if len(serialized) > max_bytes:
                temp_dir = "/tmp"
                output_id = abs(
                    hash(str(response.get("result", "")) + os.urandom(4).hex())
                )
                temp_path = os.path.join(temp_dir, f"sandbox_output_{output_id}.json")
                with open(temp_path, "w") as f:
                    f.write(serialized)

                # Build truncated response
                truncated = {
                    "success": response.get("success", False),
                    "stdout": response.get("stdout", ""),
                    "stderr": response.get("stderr", ""),
                    "result": repr(response.get("result")),
                    "error": response.get("error"),
                    "truncated": True,
                    "output_file": temp_path,
                    "truncated_bytes": len(serialized),
                }
                serialized = json.dumps(truncated)
            self.wfile.write(serialized.encode("utf-8") + b"\n")
        except Exception as exc:
            # Last resort: minimal error response
            fallback = json.dumps(
                {
                    "success": False,
                    "error": f"Failed to serialize response: {exc}",
                }
            )
            self.wfile.write(fallback.encode("utf-8") + b"\n")

    def _handle_execute(self, data: dict[str, Any]) -> None:
        """Execute a code block in the shell and write the result.

        Handles setting environment variables, loading external function
        sources, and injecting input variables before execution.

        Args:
            data: Request dict with optional keys `code`, `env_vars`,
                `external_functions`, `inputs`, and `max_output_bytes`.
        """
        code = data.get("code", "")
        env_vars = data.get("env_vars") or {}
        external_functions = data.get("external_functions") or {}
        inputs = data.get("inputs") or {}
        self._max_output_bytes = data.get("max_output_bytes", 10 * 1024 * 1024)

        if env_vars:
            for k, v in env_vars.items():
                os.environ[k] = v

        if external_functions:
            for name, func_source in external_functions.items():
                try:
                    exec(
                        textwrap.dedent(func_source),
                        shell.user_global_ns,
                    )
                except Exception:
                    pass

        if inputs:
            shell.user_ns.update(inputs)

        exec_res = shell.run_code(code)

        stdout = exec_res.stdout
        stderr = exec_res.stderr

        success = exec_res.success
        error_message: str | None = None

        if not success:
            exc = exec_res.error_before_exec or exec_res.error_in_exec
            if exc:
                error_message = _format_error(exc)
                if stderr:
                    stderr = stderr.rstrip("\n") + "\n" + error_message
                else:
                    stderr = error_message

        res_val: Any = None
        if exec_res.result is not None:
            res_val = self._serialize_result(exec_res.result)

        self._write_truncated(
            {
                "success": success,
                "stdout": stdout,
                "stderr": stderr,
                "result": res_val,
                "error": error_message,
            }
        )

    def _handle_reset(self) -> None:
        """Reset the shell state and respond with success."""
        shell.reset()
        self._write_json({"success": True})

    def _handle_install(self, data: dict[str, Any]) -> None:
        """Install PyPI packages via `uv pip install`.

        When `offline=True` is set, uses `uv --offline pip install` to
        avoid network access and rely solely on the local uv cache.

        Args:
            data: Request dict with a `packages` key containing a list of
                PyPI package names to install, and an optional `offline`
                boolean (default False).
        """
        packages = data.get("packages", [])
        offline = data.get("offline", False)
        if not packages:
            self._write_json({"success": True, "output": "No packages to install"})
            return

        cmd = ["uv", "pip", "install"]
        if offline:
            cmd.append("--offline")
        cmd.extend(packages)
        result = subprocess.run(cmd, capture_output=True, text=True)

        self._write_json(
            {
                "success": result.returncode == 0,
                "output": result.stdout,
                "error": result.stderr,
            }
        )


def run_server(socket_path: str = "/tmp/sandbox.sock") -> None:
    """Start the Unix socket server and listen for requests forever.

    Creates a `UnixStreamServer` on the given socket path, then serves
    requests indefinitely. The socket file is cleaned up on shutdown.

    Args:
        socket_path: Path to the Unix domain socket file.
            Defaults to `/tmp/sandbox.sock`.

    Example:
        >>> run_server("/tmp/sandbox.sock")
        Execution daemon listening on /tmp/sandbox.sock...
    """
    path = Path(socket_path)
    path.unlink(missing_ok=True)

    server = socketserver.UnixStreamServer(str(path), DaemonHandler)
    print(f"Execution daemon listening on {socket_path}...")
    try:
        server.serve_forever()
    finally:
        server.server_close()
        path.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--socket", default="/tmp/sandbox.sock")
    args = parser.parse_args()
    run_server(args.socket)
