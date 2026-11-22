"""The runner end of the protocol: the handshake, then heartbeats and answers until close.

Each tool call runs in its own task, so a slow query does not hold up heartbeats or other
calls. Runs over any `Transport`. `runner.websocket_client` supplies a WebSocket in production, and
tests supply an in-memory pair.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Coroutine

from runner import RUNNER_VERSION
from runner.credentials import RunnerCredentials
from runner.toolbox import Toolbox
from runner_protocol.messages import (
    HEARTBEAT_INTERVAL_SECONDS,
    PROTOCOL_VERSION,
    Challenge,
    Heartbeat,
    Hello,
    ProtocolError,
    Refusal,
    ToolCall,
    Welcome,
    decode,
    encode,
)
from runner_protocol.signing import sign_hello
from runner_protocol.transport import Transport, TransportClosedError

logger = logging.getLogger(__name__)


class HandshakeRefusedError(Exception):
    """The core refused this runner. Reconnecting will not help until someone acts."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


async def handshake(
    transport: Transport,
    credentials: RunnerCredentials,
    protocol_version: int = PROTOCOL_VERSION,
) -> Welcome:
    """Answer the core's challenge with a signed hello.

    Raises:
        HandshakeRefusedError: the core refused the hello. The reason says why.
        ProtocolError: the core sent something other than the expected frames.
        TransportClosedError: the link closed during the handshake.
    """
    challenge = decode(await transport.receive())
    if not isinstance(challenge, Challenge):
        raise ProtocolError(f"expected challenge, got {challenge.TYPE}")
    signature = sign_hello(
        credentials.private_key, challenge.nonce, credentials.runner_id, protocol_version
    )
    hello = Hello(credentials.runner_id, protocol_version, RUNNER_VERSION, signature)
    await transport.send(encode(hello))
    reply = decode(await transport.receive())
    if isinstance(reply, Refusal):
        raise HandshakeRefusedError(reply.reason)
    if not isinstance(reply, Welcome):
        raise ProtocolError(f"expected welcome, got {reply.TYPE}")
    if reply.warning:
        logger.warning(f"Core warns: {reply.warning}")
    return reply


async def run_session(
    transport: Transport,
    credentials: RunnerCredentials,
    heartbeat_interval: float = HEARTBEAT_INTERVAL_SECONDS,
    toolbox: Toolbox | None = None,
) -> None:
    """Handshake, then send heartbeats and answer the core until the link closes.

    With no `toolbox`, the runner has an empty policy and refuses every tool call.

    Raises:
        TransportClosedError: the link closed. The caller decides whether to reconnect.
        HandshakeRefusedError: as for `handshake`.
    """
    await handshake(transport, credentials)
    logger.info(f"Connected to the core as runner {credentials.runner_id}")
    session = SessionTasks(transport, toolbox or Toolbox())
    session.start(send_heartbeats(transport, heartbeat_interval))
    try:
        while True:
            session.answer(await transport.receive())
    finally:
        await session.stop()


class SessionTasks:
    """The background tasks of one session: heartbeats and the tool calls in flight."""

    def __init__(self, transport: Transport, toolbox: Toolbox) -> None:
        self.transport = transport
        self.toolbox = toolbox
        self.tasks: set[asyncio.Task[None]] = set()

    def start(self, work: Coroutine[object, object, None]) -> None:
        task = asyncio.create_task(work)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    def answer(self, text: str) -> None:
        try:
            message = decode(text)
        except ProtocolError as error:
            logger.warning(f"Core sent a malformed frame: {error}")
            return
        if isinstance(message, ToolCall):
            self.start(answer_tool_call(self.transport, self.toolbox, message))
            return
        if isinstance(message, Refusal):
            logger.warning(f"Core refused message {message.correlation_id}: {message.reason}")

    async def stop(self) -> None:
        """Cancel the tasks. A call still running loses its result (held results: ticket #10)."""
        for task in list(self.tasks):
            task.cancel()
        for task in list(self.tasks):
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task


async def send_heartbeats(transport: Transport, interval: float) -> None:
    while True:
        await transport.send(encode(Heartbeat()))
        await asyncio.sleep(interval)


async def answer_tool_call(transport: Transport, toolbox: Toolbox, call: ToolCall) -> None:
    reply = await toolbox.answer(call)
    try:
        await transport.send(encode(reply))
    except TransportClosedError:
        logger.warning(f"Link closed before the result of tool call {call.correlation_id} left")
