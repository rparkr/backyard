"""Edge case tests for the daemon module.

Covers untested paths in DaemonHandler:
  - _handle_execute with external_functions failure
  - _handle_execute with result serialization fallback
  - _handle_install with various package lists
  - _handle_reset
  - run_server function structure
  - _IncompleteInputError class
"""

from __future__ import annotations

import json
import os
import socketserver
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

import pytest

from backyard.container.daemon import (
    DaemonHandler,
    _IncompleteInputError,
    run_server,
    shell,
)


class TestIncompleteInputError:
    def test_is_syntax_error_subclass(self):
        assert issubclass(_IncompleteInputError, SyntaxError)

    def test_can_be_raised(self):
        with pytest.raises(_IncompleteInputError):
            raise _IncompleteInputError("incomplete input")

    def test_message_preserved(self):
        exc = _IncompleteInputError("test message")
        assert str(exc) == "test message"


class TestDaemonHandlerEdgeCases:
    """Test DaemonHandler methods that aren't covered by integration tests."""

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
        import socket as sock_mod

        sock = sock_mod.socket(sock_mod.AF_UNIX)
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

    def test_handle_reset(self, server, socket_path):
        self._request(socket_path, {"code": "x = 42"})
        resp = self._request(socket_path, {"type": "reset"})
        assert resp == {"success": True}
        resp = self._request(socket_path, {"code": "x"})
        assert resp["success"] is False

    def test_handle_install_no_packages(self, server, socket_path):
        resp = self._request(socket_path, {"packages": []})
        assert resp["success"] is True
        assert "No packages to install" in resp.get("output", "")

    def test_result_serialization_fallback(self, server, socket_path):
        shell.user_ns.clear()
        shell.user_global_ns.clear()

        class Unserializable:
            def __repr__(self):
                return "<Unserializable>"

        shell.user_ns["obj"] = Unserializable()
        resp = self._request(socket_path, {"code": "obj"})
        assert resp["success"] is True
        assert resp["result"] == "<Unserializable>"

    def test_external_function_exec_failure_does_not_crash(self, server, socket_path):
        resp = self._request(
            socket_path,
            {
                "code": "print('ok')",
                "external_functions": {"bad": "not valid python code @@@"},
            },
        )
        assert resp["success"] is True


class TestDaemonHandlerDirect:
    """Direct unit tests using a minimal mock server setup."""

    @pytest.fixture
    def handler(self):
        mock_rfile = MagicMock()
        mock_rfile.readline.return_value = b'{"code": "pass"}\n'
        mock_rfile.close = MagicMock()
        mock_request = MagicMock()
        mock_request.makefile.return_value = mock_rfile
        mock_client_address = ("/tmp/test.sock",)
        mock_server = MagicMock()
        h = DaemonHandler(mock_request, mock_client_address, mock_server)
        h.wfile = MagicMock()
        h.wfile.write = MagicMock()
        return h

    def test_handle_reset_directly(self, handler):
        shell.user_ns["temp"] = "value"
        handler._handle_reset()
        assert "temp" not in shell.user_ns
        handler.wfile.write.assert_called_once()

    def test_handle_execute_with_env_vars(self, handler):
        original = os.environ.get("TEST_BACKYARD_VAR")
        try:
            handler._handle_execute(
                {
                    "code": "import os; print(os.environ['TEST_BACKYARD_VAR'])",
                    "env_vars": {"TEST_BACKYARD_VAR": "env_works"},
                }
            )
            call_args = json.loads(handler.wfile.write.call_args[0][0])
            assert call_args["success"] is True
            assert "env_works" in call_args["stdout"]
        finally:
            if original is None:
                os.environ.pop("TEST_BACKYARD_VAR", None)
            else:
                os.environ["TEST_BACKYARD_VAR"] = original

    def test_handle_empty_code(self, handler):
        handler._handle_execute({"code": ""})
        call_args = json.loads(handler.wfile.write.call_args[0][0])
        assert call_args["success"] is True


class TestRunServer:
    def test_run_server_structure(self):
        with patch(
            "backyard.container.daemon.socketserver.UnixStreamServer"
        ) as mock_server:
            instance = mock_server.return_value
            with patch("backyard.container.daemon.Path.unlink"):
                run_server("/tmp/test_struct.sock")
                mock_server.assert_called_once()
                instance.serve_forever.assert_called_once()
