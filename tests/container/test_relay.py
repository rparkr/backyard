from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest

from backyard.container.relay import _exchange, main


class TestExchange:
    def test_success(self):
        mock_sock = MagicMock()
        mock_sock.recv.side_effect = [
            b'{"success": true, "result": 42}',
            b"",
        ]

        with patch("socket.socket", return_value=mock_sock):
            result = _exchange({"code": "42"})

        assert result == {"success": True, "result": 42}
        mock_sock.connect.assert_called_once()
        mock_sock.sendall.assert_called_once_with(
            json.dumps({"code": "42"}).encode() + b"\n"
        )
        mock_sock.close.assert_called_once()

    def test_chunked_response(self):
        mock_sock = MagicMock()
        mock_sock.recv.side_effect = [
            b'{"success": true, ',
            b'"result": "hello"}',
            b"",
        ]

        with patch("socket.socket", return_value=mock_sock):
            result = _exchange({"code": "print('hi')"})

        assert result == {"success": True, "result": "hello"}

    def test_socket_closed_on_error(self):
        mock_sock = MagicMock()
        mock_sock.connect.side_effect = ConnectionError("refused")

        with patch("socket.socket", return_value=mock_sock):
            with pytest.raises(ConnectionError):
                _exchange({"code": "x"})

        mock_sock.close.assert_called_once()

    def test_socket_closed_on_json_error(self):
        mock_sock = MagicMock()
        mock_sock.recv.side_effect = [b"not json", b""]

        with patch("socket.socket", return_value=mock_sock):
            with pytest.raises(json.JSONDecodeError):
                _exchange({"code": "x"})

        mock_sock.close.assert_called_once()


class TestMain:
    def test_main_success(self, capsys):
        input_data = json.dumps({"code": "42"}) + "\n"

        with patch("sys.stdin", MagicMock(__iter__=lambda _: iter([input_data]))):
            with patch(
                "backyard.container.relay._exchange",
                return_value={"success": True, "result": 42},
            ):
                main()

        captured = capsys.readouterr()
        expected = json.dumps({"success": True, "result": 42}) + "\n"
        assert captured.out == expected

    def test_main_multiple_lines(self, capsys):
        lines = [
            json.dumps({"code": "1"}) + "\n",
            json.dumps({"code": "2"}) + "\n",
        ]

        with patch("sys.stdin", MagicMock(__iter__=lambda _: iter(lines))):
            with patch(
                "backyard.container.relay._exchange",
                side_effect=[
                    {"success": True, "result": 1},
                    {"success": True, "result": 2},
                ],
            ):
                main()

        captured = capsys.readouterr()
        outputs = captured.out.strip().split("\n")
        assert json.loads(outputs[0]) == {"success": True, "result": 1}
        assert json.loads(outputs[1]) == {"success": True, "result": 2}

    def test_main_skips_empty_lines(self, capsys):
        lines = ["\n", json.dumps({"code": "42"}) + "\n"]

        with patch("sys.stdin", MagicMock(__iter__=lambda _: iter(lines))):
            with patch(
                "backyard.container.relay._exchange",
                return_value={"success": True, "result": 42},
            ):
                main()

        captured = capsys.readouterr()
        assert json.loads(captured.out.strip()) == {"success": True, "result": 42}

    def test_main_exchange_error(self, capsys):
        input_data = json.dumps({"code": "bad"}) + "\n"

        with patch("sys.stdin", MagicMock(__iter__=lambda _: iter([input_data]))):
            with patch(
                "backyard.container.relay._exchange",
                side_effect=RuntimeError("socket broken"),
            ):
                main()

        captured = capsys.readouterr()
        result = json.loads(captured.out.strip())
        assert result["success"] is False
        assert "socket broken" in result["error"]

    def test_main_invalid_json_from_stdin(self, capsys):
        with patch("sys.stdin", MagicMock(__iter__=lambda _: iter(["not json\n"]))):
            with patch("backyard.container.relay._exchange") as mock_exchange:
                main()

        captured = capsys.readouterr()
        result = json.loads(captured.out.strip())
        assert result["success"] is False
        assert "Expecting value" in result["error"]
        mock_exchange.assert_not_called()
