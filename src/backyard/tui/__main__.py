"""Textual-based TUI for interacting with backyard sandboxes.

Usage:
    sandbox
"""

from __future__ import annotations

try:
    import textual  # noqa: F401
except ImportError:
    import sys

    print(
        "The TUI extra is required. Install with: uv add backyard[tui]",
        file=sys.stderr,
    )
    sys.exit(1)

from backyard.tui.app import SandboxApp

app = SandboxApp()

if __name__ == "__main__":
    app.run()
