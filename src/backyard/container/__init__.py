"""Container-internal components for the sandbox.

This package contains scripts that run *inside* the container:
  - `backyard.container.daemon`: Unix socket server for stateful Python execution
  - `backyard.container.relay`: Bridges `docker exec` I/O to the daemon socket
"""
