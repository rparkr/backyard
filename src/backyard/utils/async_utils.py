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
_BACKGROUND_LOOP_THREAD_ID: int | None = None


def get_background_loop() -> asyncio.AbstractEventLoop:
    """Get or create the shared background asyncio event loop.

    The loop runs in a daemon thread and persists for the lifetime of the
    process. It is used by `run_sync` to execute coroutines from
    synchronous code.

    Returns:
        The shared `asyncio.AbstractEventLoop` instance.
    """
    global _BACKGROUND_LOOP, _BACKGROUND_LOOP_THREAD_ID
    if _BACKGROUND_LOOP is None:
        with _BACKGROUND_LOOP_LOCK:
            if _BACKGROUND_LOOP is None:
                loop_thread = _AsyncLoopThread()
                _BACKGROUND_LOOP = loop_thread.loop
                _BACKGROUND_LOOP_THREAD_ID = loop_thread.thread.ident
    return _BACKGROUND_LOOP


def is_background_loop_thread() -> bool:
    """Return whether the current thread runs the shared background loop.

    Returns:
        `True` when executing on the background loop's own thread,
        otherwise `False`. This is used by `run_sync` to detect re-entrant
        calls that would deadlock.
    """
    return (
        _BACKGROUND_LOOP_THREAD_ID is not None
        and threading.get_ident() == _BACKGROUND_LOOP_THREAD_ID
    )


def run_sync(coro: Any) -> Any:
    """Run a coroutine synchronously using the shared background event loop.

    Args:
        coro: An awaitable coroutine object.

    Returns:
        The return value of the coroutine.

    Raises:
        RuntimeError: If called from the background loop's own thread. The
            loop cannot make progress while its only thread blocks waiting
            for a coroutine scheduled onto itself, so the call is rejected
            instead of deadlocking.
        Any exception raised by the coroutine.
    """
    loop = get_background_loop()
    if is_background_loop_thread():
        # Blocking the loop's only thread to wait for work scheduled onto that
        # same loop can never complete. Close the coroutine to suppress an
        # "unawaited coroutine" warning before raising.
        close = getattr(coro, "close", None)
        if callable(close):
            close()
        raise RuntimeError(
            "run_sync() cannot be called from the shared background event "
            "loop thread; this would deadlock. Await the coroutine directly, "
            "or run the blocking work in a separate thread."
        )
    future = asyncio.run_coroutine_threadsafe(coro, loop)
    return future.result()
