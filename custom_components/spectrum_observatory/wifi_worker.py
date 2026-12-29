"""Cooperative cancellation between read-only Wi-Fi operations."""

import asyncio
from concurrent.futures import CancelledError
from contextvars import ContextVar
from threading import Event

# to_thread copies the calling context. Share only this invocation's signal
# with the worker, even when Core reuses a thread for a different observer.
_stop: ContextVar[Event | None] = ContextVar("wifi_read_stop", default=None)


async def async_read(read, /, *args, **kwargs):
    """Stop subsequent requests without blocking Core on an in-flight syscall."""
    stop = Event()
    token = _stop.set(stop)
    try:
        return await asyncio.to_thread(read, *args, **kwargs)
    except asyncio.CancelledError:
        stop.set()
        raise
    finally:
        _stop.reset(token)


def check_cancelled() -> None:
    """Unwind the worker through normal socket and descriptor cleanup."""
    stop = _stop.get()
    if stop is not None and stop.is_set():
        # OSError is recoverable for individual radios. Stop the whole read.
        raise CancelledError
