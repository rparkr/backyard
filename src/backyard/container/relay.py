#!/usr/bin/env python3
"""Bridge `docker exec` stdin/stdout to the daemon's internal Unix socket.

Reads one JSON request per line of stdin, forwards it to the daemon's Unix
socket, writes one JSON response line to stdout. Loops forever (one exec
session handles many requests).

Intended to be run inside the container sandbox as::

    docker exec -i <container> python3 /sandbox/relay.py

Usage:
    $ echo '{"code": "print(1+1)"}' | python -m backyard.relay
"""

import json
import socket
import sys

SOCKET_PATH = "/tmp/sandbox.sock"
SINGLE_EXEC_TIMEOUT_SECONDS = 120
BYTES_TO_READ_PER_CHUNK = 4096


def _exchange(payload: dict) -> dict:
    """Send a JSON payload to the daemon Unix socket and return the response.

    Connects to the daemon's Unix socket at `SOCKET_PATH`, sends the
    payload as a JSON line, and reads the full response.

    Args:
        payload: A JSON-serializable dict to send to the daemon.

    Returns:
        dict: The JSON response from the daemon.

    Raises:
        json.JSONDecodeError: If the daemon's response is not valid JSON.
    """
    sock = socket.socket(socket.AF_UNIX)
    sock.settimeout(SINGLE_EXEC_TIMEOUT_SECONDS)
    try:
        sock.connect(SOCKET_PATH)
        sock.sendall(json.dumps(payload).encode("utf-8") + b"\n")
        response = b""
        while True:
            chunk = sock.recv(BYTES_TO_READ_PER_CHUNK)
            if not chunk:
                break
            response += chunk
    finally:
        try:
            sock.close()
        except Exception:
            pass
    return json.loads(response.decode("utf-8"))


def main() -> None:
    """Read JSON requests from stdin, forward to daemon, write responses to stdout.

    Reads stdin line by line. Each non-empty line is parsed as JSON, sent to
    the daemon via `_exchange`, and the JSON response is written to stdout.
    If parsing or exchange fails, a `{"success": false, "error": "..."}`
    response is written instead.
    """
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
            result = _exchange(payload)
            sys.stdout.write(json.dumps(result) + "\n")
            sys.stdout.flush()
        except Exception as exc:
            sys.stdout.write(json.dumps({"success": False, "error": str(exc)}) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
