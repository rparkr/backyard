from __future__ import annotations

import json
import socketserver
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
import pytest

from backyard.container.daemon import (
    DaemonHandler,
    SandboxShell,
    ShellResult,
    _classify_syntax_error,
    _format_error,
    _strip_ansi,
)


class TestShellResult:
    def test_default_construction(self):
        r = ShellResult(success=True)
        assert r.success is True
        assert r.result is None
        assert r.stdout == ""
        assert r.stderr == ""
        assert r.error_before_exec is None
        assert r.error_in_exec is None

    def test_all_fields(self):
        exc = ValueError("bad")
        r = ShellResult(
            success=False,
            result=42,
            stdout="out",
            stderr="err",
            error_before_exec=exc,
            error_in_exec=None,
        )
        assert r.success is False
        assert r.result == 42
        assert r.stdout == "out"
        assert r.stderr == "err"
        assert r.error_before_exec is exc


class TestHelpers:
    def test_strip_ansi(self):
        assert _strip_ansi("\x1b[31mred\x1b[0m") == "red"
        assert _strip_ansi("no ansi") == "no ansi"

    def test_format_error(self):
        result = _format_error(ValueError("oops"))
        assert result == "ValueError: oops"

    def test_format_error_empty_message(self):
        result = _format_error(ValueError(""))
        assert "ValueError:" in result

    def test_format_error_strips_ansi(self):
        result = _format_error(ValueError("\x1b[31mbad\x1b[0m"))
        assert result == "ValueError: bad"

    def test_classify_syntax_error_eof(self):
        exc = SyntaxError("unexpected EOF while parsing")
        result = _classify_syntax_error(exc)
        assert isinstance(result, SyntaxError)
        assert "unexpected eof" in str(result).lower()

    def test_classify_syntax_error_incomplete(self):
        exc = SyntaxError("expected an indented block")
        result = _classify_syntax_error(exc)
        assert "IncompleteInputError" in type(result).__name__

    def test_classify_syntax_error_other(self):
        exc = SyntaxError("invalid syntax")
        result = _classify_syntax_error(exc)
        assert type(result).__name__ == "SyntaxError"


class TestSandboxShell:
    def test_run_code_simple(self):
        shell = SandboxShell()
        r = shell.run_code("x = 1 + 2")
        assert r.success is True
        assert shell.user_ns["x"] == 3

    def test_empty_code(self):
        shell = SandboxShell()
        r = shell.run_code("")
        assert r.success is True
        r = shell.run_code("   ")
        assert r.success is True

    def test_last_expr_as_result(self):
        shell = SandboxShell()
        r = shell.run_code("42")
        assert r.success is True
        assert r.result == 42

    def test_stdout_capture(self):
        shell = SandboxShell()
        r = shell.run_code("print('hello')")
        assert r.success is True
        assert r.stdout == "hello\n"

    def test_stderr_capture(self):
        shell = SandboxShell()
        r = shell.run_code("import sys; print('err', file=sys.stderr)")
        assert r.success is True
        assert "err" in r.stderr

    def test_stateful(self):
        shell = SandboxShell()
        shell.run_code("x = 10")
        r = shell.run_code("x + 5")
        assert r.result == 15

    def test_syntax_error(self):
        shell = SandboxShell()
        r = shell.run_code("if True print('x')")
        assert r.success is False
        assert r.error_before_exec is not None

    def test_runtime_error(self):
        shell = SandboxShell()
        r = shell.run_code("1/0")
        assert r.success is False
        assert r.error_in_exec is not None

    def test_incomplete_input(self):
        shell = SandboxShell()
        r = shell.run_code("if True:")
        assert r.success is False
        assert "IncompleteInputError" in type(r.error_before_exec).__name__

    def test_reset_clears_state(self):
        shell = SandboxShell()
        shell.run_code("x = 1")
        shell.reset()
        assert "x" not in shell.user_ns

    def test_multi_stmt_with_result(self):
        shell = SandboxShell()
        r = shell.run_code("x = 5\nx * 2")
        assert r.result == 10
        assert shell.user_ns["x"] == 5

    def test_function_def(self):
        shell = SandboxShell()
        r = shell.run_code("def f(): return 42")
        assert r.success is True
        assert r.result is None
        assert shell.user_ns["f"] is not None

    def test_class_def(self):
        shell = SandboxShell()
        r = shell.run_code("class A: pass")
        assert r.success is True


class TestDaemonHandler:
    """Integration test: run a DaemonHandler server and communicate over a Unix socket."""

    @pytest.fixture
    def socket_path(self):
        with TemporaryDirectory() as tmpdir:
            yield str(Path(tmpdir) / "test.sock")

    @pytest.fixture
    def server(self, socket_path):
        server = socketserver.UnixStreamServer(socket_path, DaemonHandler)
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        yield server
        server.shutdown()

    def _request(self, socket_path: str, payload: dict) -> dict:
        import socket

        sock = socket.socket(socket.AF_UNIX)
        try:
            sock.connect(socket_path)
            sock.sendall(json.dumps(payload).encode() + b"\n")
            response = b""
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                response += chunk
            return json.loads(response.decode())
        finally:
            sock.close()

    def test_ping(self, server, socket_path):
        resp = self._request(socket_path, {"type": "ping"})
        assert resp == {"success": True}

    def test_execute_simple(self, server, socket_path):
        resp = self._request(socket_path, {"code": "print('hi')"})
        assert resp["success"] is True
        assert "hi" in resp["stdout"]

    def test_execute_result(self, server, socket_path):
        resp = self._request(socket_path, {"code": "42"})
        assert resp["success"] is True
        assert resp["result"] == 42

    def test_execute_stateful(self, server, socket_path):
        self._request(socket_path, {"code": "x = 10"})
        resp = self._request(socket_path, {"code": "x + 5"})
        assert resp["result"] == 15

    def test_execute_syntax_error(self, server, socket_path):
        resp = self._request(socket_path, {"code": "if True print('x')"})
        assert resp["success"] is False
        assert "SyntaxError" in resp["error"]

    def test_execute_runtime_error(self, server, socket_path):
        resp = self._request(socket_path, {"code": "1/0"})
        assert resp["success"] is False
        assert "ZeroDivisionError" in resp["error"]

    def test_reset(self, server, socket_path):
        self._request(socket_path, {"code": "x = 1"})
        resp = self._request(socket_path, {"type": "reset"})
        assert resp == {"success": True}
        resp = self._request(socket_path, {"code": "x"})
        assert resp["success"] is False
        assert "NameError" in resp["error"]

    def test_env_vars(self, server, socket_path):
        resp = self._request(
            socket_path,
            {
                "code": "import os; os.environ.get('MY_VAR')",
                "env_vars": {"MY_VAR": "hello"},
            },
        )
        assert resp["result"] == "hello"

    def test_inputs(self, server, socket_path):
        resp = self._request(
            socket_path,
            {
                "code": "name",
                "inputs": {"name": "world"},
            },
        )
        assert resp["result"] == "world"

    def test_invalid_json(self, server, socket_path):
        import socket

        sock = socket.socket(socket.AF_UNIX)
        try:
            sock.connect(socket_path)
            sock.sendall(b"not json\n")
            response = sock.recv(4096)
            result = json.loads(response.decode())
            assert result["success"] is False
            assert "Invalid JSON" in result["error"]
        finally:
            sock.close()

    def test_unknown_request(self, server, socket_path):
        resp = self._request(socket_path, {"type": "unknown"})
        assert resp["success"] is False
        assert "Unknown request" in resp["error"]


class TestSerializeResult:
    """Tests for the duck-typed _serialize_result method on DaemonHandler."""

    def test_none_result(self):
        assert DaemonHandler._serialize_result(None) is None

    def test_basic_types(self):
        assert DaemonHandler._serialize_result(42) == 42
        assert DaemonHandler._serialize_result("hello") == "hello"
        assert DaemonHandler._serialize_result(True) is True

    def test_list(self):
        assert DaemonHandler._serialize_result([1, 2, 3]) == [1, 2, 3]

    def test_dict(self):
        assert DaemonHandler._serialize_result({"a": 1}) == {"a": 1}

    def test_json_roundtrip_fallback(self):
        class Custom:
            def __init__(self, val):
                self.val = val

        class Repr:
            def __repr__(self):
                return "custom-repr"

        result = DaemonHandler._serialize_result(Repr())
        assert result == "custom-repr"

    def test_to_json_method(self):
        """Objects with .to_json() return the method's output."""

        class HasToJson:
            def to_json(self):
                return '{"key": "value"}'

        assert DaemonHandler._serialize_result(HasToJson()) == '{"key": "value"}'

    def test_write_json_method(self):
        """Objects with .write_json() — like Polars DataFrames."""

        class HasWriteJson:
            def write_json(self):
                return '[{"a": 1}]'

        assert DaemonHandler._serialize_result(HasWriteJson()) == '[{"a": 1}]'

    def test_as_json_method(self):
        class HasAsJson:
            def as_json(self):
                return {"nested": True}

        assert DaemonHandler._serialize_result(HasAsJson()) == {"nested": True}

    def test_json_method(self):
        """Objects with .json() — like httpx2 Response objects."""

        class HasJson:
            def json(self):
                return [1, 2, 3]

        assert DaemonHandler._serialize_result(HasJson()) == [1, 2, 3]

    def test_duck_typing_precedence(self):
        """to_json > write_json > as_json > json."""

        class Duck:
            def to_json(self):
                return "to_json"

            def write_json(self):
                return "write_json"

            def json(self):
                return "json"

        assert DaemonHandler._serialize_result(Duck()) == "to_json"

    def test_write_json_over_as_json_and_json(self):
        class Duck:
            def write_json(self):
                return "write_json"

            def as_json(self):
                return "as_json"

            def json(self):
                return "json"

        assert DaemonHandler._serialize_result(Duck()) == "write_json"

    def test_duck_method_raises_falls_through(self):
        """If a duck method raises, we try the next fallback."""

        class RaisesThenFallback:
            def to_json(self):
                raise ValueError("nope")

            def json(self):
                return "fallback"

        assert DaemonHandler._serialize_result(RaisesThenFallback()) == "fallback"

    def test_all_duck_methods_raise_uses_json_dumps(self):
        class AllRaise:
            def to_json(self):
                raise ValueError

            def write_json(self):
                raise TypeError

            def as_json(self):
                raise RuntimeError

            def json(self):
                raise Exception

        result = DaemonHandler._serialize_result(AllRaise())
        assert "AllRaise" in result

    def test_not_serializable_object_uses_repr(self):
        class NotSerializable:
            def __repr__(self):
                return "NotSerializable()"

        result = DaemonHandler._serialize_result(NotSerializable())
        assert result == "NotSerializable()"
