"""Pause on disconnect: tool calls outlive their link, and their replies wait for the next one.

One outbox lives as long as the runner process (ADR 0004). Each session attaches its link to
it. When a link drops mid-step, the step keeps running to its end; it is never cancelled half
way. Its reply, already redacted, is held in memory. The runner starts no new step while it
has no link, because steps only start when the core asks over a link. When the next session
attaches, the outbox sends every held reply first, oldest first.

Held replies live in memory only. If the runner process stops while it holds replies, they
are lost, and the core's records for those calls stay unanswered.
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
    """Runs tool calls, sends their replies over the current link, and holds them without one."""

    def __init__(self) -> None:
        self.transport: Transport | None = None
        self.held: list[ToolReply] = []
        self.in_flight: set[asyncio.Task[None]] = set()
        self.lock = asyncio.Lock()

    async def attach(self, transport: Transport) -> None:
        """Use `transport` from now on, and send it every held reply, oldest first."""
        async with self.lock:
            self.transport = transport
            while self.held:
                if not await self.send(self.held[0]):
                    return
                delivered = self.held.pop(0)
                logger.info(f"Delivered held reply {delivered.correlation_id}")

    def detach(self, transport: Transport) -> None:
        if self.transport is transport:
            self.transport = None

    def start(self, work: Coroutine[object, object, None]) -> None:
        """Run one tool call. A dropped link does not cancel it."""
        task = asyncio.create_task(work)
        self.in_flight.add(task)
        task.add_done_callback(self.in_flight.discard)

    async def deliver(self, reply: ToolReply) -> None:
        """Send the reply now if a link is up, or hold it for the next link."""
        async with self.lock:
            if await self.send(reply):
                return
            logger.warning(f"No link to the core; holding reply {reply.correlation_id}")
            self.held.append(reply)

    async def send(self, reply: ToolReply) -> bool:
        """Send over the current link. False, and the link is forgotten, if there is none."""
        if self.transport is None:
            return False
        try:
            await self.transport.send(encode(reply))
        except TransportClosedError:
            self.transport = None
            return False
        return True
