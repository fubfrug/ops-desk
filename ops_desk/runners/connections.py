"""The open runner connections in this core process, so a revoke can drop one at once.

The registry is per process. ADR 0009 runs the runner WebSocket in the same single ASGI
process as the HTTP views, so a revoke request always reaches the registry that holds the
connection. Running more than one core process needs a cross-process signal first; see the ADR.
"""

from __future__ import annotations

import asyncio
import logging
import threading

from runner_protocol.transport import Transport

logger = logging.getLogger(__name__)


class ConnectionRegistry:
    """Open connections by runner ID. Safe to call from the event loop and from view threads."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.open: dict[int, tuple[Transport, asyncio.AbstractEventLoop]] = {}

    def add(self, runner_id: int, transport: Transport) -> None:
        """Register a connection. Call from the event loop that serves it.

        A runner holds at most one connection. An older one for the same runner is closed.
        """
        entry = (transport, asyncio.get_running_loop())
        with self.lock:
            previous = self.open.get(runner_id)
            self.open[runner_id] = entry
        if previous is not None:
            close_soon(previous, "replaced by a newer connection")

    def remove(self, runner_id: int, transport: Transport) -> None:
        with self.lock:
            current = self.open.get(runner_id)
            if current is not None and current[0] is transport:
                del self.open[runner_id]

    def drop(self, runner_id: int, reason: str) -> None:
        """Close the runner's connection, if it has one, from any thread."""
        with self.lock:
            entry = self.open.pop(runner_id, None)
        if entry is not None:
            logger.info(f"Dropping connection of runner {runner_id}: {reason}")
            close_soon(entry, reason)


def close_soon(entry: tuple[Transport, asyncio.AbstractEventLoop], reason: str) -> None:
    transport, loop = entry
    asyncio.run_coroutine_threadsafe(transport.close(reason), loop)


open_connections = ConnectionRegistry()
