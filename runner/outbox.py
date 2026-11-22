"""Tool calls in flight and the replies they send, across connections.

One outbox lives as long as the runner process. Each session attaches its link to it.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Coroutine

from runner_protocol.messages import Refusal, ToolError, ToolResult, encode
from runner_protocol.transport import Transport, TransportClosedError

logger = logging.getLogger(__name__)

type ToolReply = ToolResult | ToolError | Refusal


class Outbox:
    """Runs tool calls and sends their replies over the current link."""

    def __init__(self) -> None:
        self.transport: Transport | None = None
        self.in_flight: set[asyncio.Task[None]] = set()

    async def attach(self, transport: Transport) -> None:
        self.transport = transport

    def detach(self, transport: Transport) -> None:
        if self.transport is transport:
            self.transport = None

    def start(self, work: Coroutine[object, object, None]) -> None:
        task = asyncio.create_task(work)
        self.in_flight.add(task)
        task.add_done_callback(self.in_flight.discard)

    async def deliver(self, reply: ToolReply) -> None:
        if self.transport is None:
            return
        try:
            await self.transport.send(encode(reply))
        except TransportClosedError:
            logger.warning(f"Link closed before reply {reply.correlation_id} left")
