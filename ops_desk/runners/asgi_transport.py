"""The ASGI WebSocket adapter: turns ASGI events into the protocol `Transport` (ADR 0011)."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from typing import Any

from ops_desk.runners.gateway import serve_runner
from runner_protocol.transport import TransportClosedError

type Receive = Callable[[], Awaitable[dict[str, Any]]]
type Send = Callable[[dict[str, Any]], Awaitable[None]]

# WebSocket close reasons must fit in a control frame (123 bytes).
MAX_CLOSE_REASON = 120


class AsgiWebSocketTransport:
    """The core end of one accepted runner WebSocket."""

    def __init__(self, receive: Receive, send: Send) -> None:
        self.receive_event = receive
        self.send_event = send
        self.closed = asyncio.Event()
        self.close_reason: str | None = None

    async def send(self, text: str) -> None:
        if self.close_reason is not None:
            raise TransportClosedError(self.close_reason)
        await self.send_event({"type": "websocket.send", "text": text})

    async def receive(self) -> str:
        """Wait for a frame, or for `close` from another task, whichever comes first."""
        if self.close_reason is not None:
            raise TransportClosedError(self.close_reason)
        next_event = asyncio.ensure_future(self.receive_event())
        close_called = asyncio.ensure_future(self.closed.wait())
        done, pending = await asyncio.wait(
            {next_event, close_called}, return_when=asyncio.FIRST_COMPLETED
        )
        for task in pending:
            task.cancel()
        if next_event not in done:
            raise TransportClosedError(self.close_reason)
        event = next_event.result()
        if event["type"] == "websocket.disconnect":
            self.close_reason = self.close_reason or "runner disconnected"
            self.closed.set()
            raise TransportClosedError(self.close_reason)
        return event.get("text") or ""

    async def close(self, reason: str) -> None:
        if self.close_reason is not None:
            return
        self.close_reason = reason
        self.closed.set()
        close_event = {"type": "websocket.close", "code": 1000, "reason": reason[:MAX_CLOSE_REASON]}
        # The runner may have gone already; then there is nobody left to tell.
        with contextlib.suppress(OSError, RuntimeError):
            await self.send_event(close_event)


async def runner_websocket(scope: dict[str, Any], receive: Receive, send: Send) -> None:
    """Accept a runner WebSocket and serve the protocol on it until it closes."""
    event = await receive()
    if event["type"] != "websocket.connect":
        return
    await send({"type": "websocket.accept"})
    await serve_runner(AsgiWebSocketTransport(receive, send))
