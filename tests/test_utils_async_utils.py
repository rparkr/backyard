"""Unit tests for backyard.utils.async_utils."""

from __future__ import annotations

import asyncio

from backyard.utils.async_utils import get_background_loop, run_sync


class TestRunSync:
    def test_runs_coroutine_synchronously(self):
        async def add(a: int, b: int) -> int:
            return a + b

        assert run_sync(add(2, 3)) == 5

    def test_raises_when_called_from_background_loop_thread(self):
        """`run_sync` must refuse to block the loop it is already running on."""
        loop = get_background_loop()
        captured: dict[str, object] = {}

        async def inner() -> None:
            try:
                run_sync(asyncio.sleep(0))
            except RuntimeError as exc:
                captured["error"] = str(exc)

        asyncio.run_coroutine_threadsafe(inner(), loop).result(timeout=5)

        assert "background event loop" in str(captured.get("error", ""))
