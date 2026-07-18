"""Shared background event loop for running async code synchronously.

Provides:
  - A persistent background asyncio event loop
  - Synchronous wrapper for running coroutines via the background loop
"""

from __future__ import annotations

import asyncio
import threading
from typing import Any


class _AsyncLoopThread:
    """A daemon thread that runs a dedicated asyncio event loop.

    Used by `get_background_loop` to provide a persistent event loop
    for running coroutines synchronously via `run_sync`.
    """

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(
            target=self.loop.run_forever, name="AsyncLoopThread", daemon=True
        )
        self.thread.start()


_BACKGROUND_LOOP_LOCK = threading.Lock()
_BACKGROUND_LOOP: asyncio.AbstractEventLoop | None = None


def get_background_loop() -> asyncio.AbstractEventLoop:
    """Get or create the shared background asyncio event loop.

    The loop runs in a daemon thread and persists for the lifetime of the
    process. It is used by `run_sync` to execute coroutines from
    synchronous code.

    Returns:
        The shared `asyncio.AbstractEventLoop` instance.
    """
    global _BACKGROUND_LOOP
    if _BACKGROUND_LOOP is None:
        with _BACKGROUND_LOOP_LOCK:
            if _BACKGROUND_LOOP is None:
                _BACKGROUND_LOOP = _AsyncLoopThread().loop
    return _BACKGROUND_LOOP


def run_sync(coro: Any) -> Any:
    """Run a coroutine synchronously using the shared background event loop.

    Args:
        coro: An awaitable coroutine object.

    Returns:
        The return value of the coroutine.

    Raises:
        Any exception raised by the coroutine.
    """
    loop = get_background_loop()
    future = asyncio.run_coroutine_threadsafe(coro, loop)
    return future.result()
