"""The transport both protocol ends run over, and an in-memory pair for tests and local runs.

Production uses a WebSocket on each side. Each adapter offers the same three methods, so the
core gateway and the runner session never see which transport carries their frames.
"""

from __future__ import annotations

import asyncio
from typing import Protocol

# WebSocket close reasons must fit in a control frame (123 bytes). Both ends cut to this length.
MAX_CLOSE_REASON = 120


class TransportClosedError(Exception):
    """The connection is closed. The message holds the close reason when one is known."""


class Transport(Protocol):
    """One end of a connection that carries text frames."""

    async def send(self, text: str) -> None:
        """Raises: TransportClosedError: the connection is closed."""
        ...

    async def receive(self) -> str:
        """Wait for the next frame. Raises: TransportClosedError: the connection closed."""
        ...

    async def close(self, reason: str) -> None:
        """Close both directions. Safe to call more than once and from either end."""
        ...


class ClosedMarker:
    """Put in an inbox when the connection closes, so a waiting `receive` wakes up."""

    def __init__(self, reason: str) -> None:
        self.reason = reason


class InMemoryTransport:
    """One end of an in-memory connection. Create both ends with `memory_transport_pair`."""

    def __init__(self) -> None:
        self.inbox: asyncio.Queue[str | ClosedMarker] = asyncio.Queue()
        self.peer: InMemoryTransport | None = None
        self.close_reason: str | None = None

    async def send(self, text: str) -> None:
        if self.close_reason is not None or self.peer is None:
            raise TransportClosedError(self.close_reason or "not connected")
        self.peer.inbox.put_nowait(text)

    async def receive(self) -> str:
        frame = await self.inbox.get()
        if isinstance(frame, ClosedMarker):
            self.inbox.put_nowait(frame)
            raise TransportClosedError(frame.reason)
        return frame

    async def close(self, reason: str) -> None:
        for end in (self, self.peer):
            if end is not None and end.close_reason is None:
                end.close_reason = reason
                end.inbox.put_nowait(ClosedMarker(reason))


def memory_transport_pair() -> tuple[InMemoryTransport, InMemoryTransport]:
    """Return two connected ends. Call this inside the event loop that will use them."""
    first, second = InMemoryTransport(), InMemoryTransport()
    first.peer, second.peer = second, first
    return first, second
