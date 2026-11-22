"""The open runner connections in this core process, and the tool calls waiting on each.

The registry is per process. ADR 0011 runs the runner WebSocket in the same single ASGI
process as the HTTP views, so a revoke request or a tool call always reaches the registry that
holds the connection. Running more than one core process needs a cross-process signal first;
see the ADR.
"""

from __future__ import annotations

import asyncio
import logging
import threading

from runner_protocol.messages import Refusal, ToolCall, ToolError, ToolResult, encode
from runner_protocol.transport import Transport, TransportClosedError

logger = logging.getLogger(__name__)

type ToolReply = ToolResult | ToolError | Refusal


class RunnerUnavailableError(Exception):
    """The runner's connection closed before it answered. The message says why."""


class RunnerConnection:
    """One admitted runner connection: its transport, its event loop, and calls in flight.

    Each pending call is a future keyed by the call's correlation ID. Only touch `pending`
    from the connection's own event loop.
    """

    def __init__(self, transport: Transport, loop: asyncio.AbstractEventLoop) -> None:
        self.transport = transport
        self.loop = loop
        self.pending: dict[str, asyncio.Future[ToolReply]] = {}

    async def call(self, call: ToolCall, timeout: float) -> ToolReply:
        """Send the call and wait for its reply. Run this on the connection's event loop.

        Raises:
            TimeoutError: no reply within `timeout` seconds.
            RunnerUnavailableError: the connection closed first.
        """
        reply: asyncio.Future[ToolReply] = self.loop.create_future()
        self.pending[call.correlation_id] = reply
        try:
            await self.transport.send(encode(call))
            async with asyncio.timeout(timeout):
                return await reply
        except TransportClosedError as closed:
            raise RunnerUnavailableError(f"runner connection closed: {closed}") from closed
        finally:
            self.pending.pop(call.correlation_id, None)

    def settle(self, reply: ToolReply) -> bool:
        """Hand a reply to the call waiting for it. False if no call waits for that ID."""
        waiting = self.pending.get(reply.correlation_id)
        if waiting is None or waiting.done():
            return False
        waiting.set_result(reply)
        return True

    def fail_pending(self, reason: str) -> None:
        for waiting in self.pending.values():
            if not waiting.done():
                waiting.set_exception(RunnerUnavailableError(reason))


class ConnectionRegistry:
    """Open connections by runner ID. Safe to call from the event loop and from view threads."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.open: dict[int, RunnerConnection] = {}

    def add(self, runner_id: int, transport: Transport) -> RunnerConnection:
        """Register a connection. Call from the event loop that serves it.

        A runner holds at most one connection. An older one for the same runner is closed.
        """
        connection = RunnerConnection(transport, asyncio.get_running_loop())
        with self.lock:
            previous = self.open.get(runner_id)
            self.open[runner_id] = connection
        if previous is not None:
            close_soon(previous, "replaced by a newer connection")
        return connection

    def remove(self, runner_id: int, connection: RunnerConnection) -> None:
        with self.lock:
            if self.open.get(runner_id) is connection:
                del self.open[runner_id]

    def get(self, runner_id: int) -> RunnerConnection | None:
        with self.lock:
            return self.open.get(runner_id)

    def drop(self, runner_id: int, reason: str) -> None:
        """Close the runner's connection, if it has one, from any thread."""
        with self.lock:
            connection = self.open.pop(runner_id, None)
        if connection is not None:
            logger.info(f"Dropping connection of runner {runner_id}: {reason}")
            close_soon(connection, reason)


def close_soon(connection: RunnerConnection, reason: str) -> None:
    asyncio.run_coroutine_threadsafe(connection.transport.close(reason), connection.loop)


open_connections = ConnectionRegistry()
