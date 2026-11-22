"""The runner's outbound WebSocket to the core, with reconnect.

The runner always dials out to the core; the core never connects in (ADR 0004). A dropped
link is retried with backoff. A refused hello (revoked, or an unsupported protocol version)
is final: retrying cannot help, so `run_forever` raises it. While the link is down the runner
pauses: steps in flight finish and hold their replies, and no new step starts.
"""

from __future__ import annotations

import asyncio
import logging
import time

import websockets
from websockets.asyncio.client import ClientConnection
from websockets.exceptions import ConnectionClosed, InvalidHandshake

from runner.credentials import RunnerCredentials
from runner.outbox import Outbox
from runner.session import run_session
from runner.toolbox import Toolbox
from runner_protocol.endpoints import CONNECT_PATH
from runner_protocol.messages import ProtocolError
from runner_protocol.transport import MAX_CLOSE_REASON, TransportClosedError

logger = logging.getLogger(__name__)

FIRST_RETRY_SECONDS = 1.0
LONGEST_RETRY_SECONDS = 60.0


class WebSocketTransport:
    """The runner end of one WebSocket connection."""

    def __init__(self, connection: ClientConnection) -> None:
        self.connection = connection

    async def send(self, text: str) -> None:
        try:
            await self.connection.send(text)
        except ConnectionClosed as closed:
            raise TransportClosedError(close_reason(closed)) from closed

    async def receive(self) -> str:
        try:
            frame = await self.connection.recv()
        except ConnectionClosed as closed:
            raise TransportClosedError(close_reason(closed)) from closed
        return frame if isinstance(frame, str) else frame.decode()

    async def close(self, reason: str) -> None:
        await self.connection.close(reason=reason[:MAX_CLOSE_REASON])


def close_reason(closed: ConnectionClosed) -> str:
    if closed.rcvd is not None and closed.rcvd.reason:
        return closed.rcvd.reason
    return "connection closed"


def websocket_url(core_url: str) -> str:
    """`https://core` becomes `wss://core/runner/connect/`; `http` becomes `ws`."""
    scheme, rest = core_url.rstrip("/").split("://", 1)
    websocket_scheme = "wss" if scheme == "https" else "ws"
    return f"{websocket_scheme}://{rest}{CONNECT_PATH}"


async def connect_once(
    credentials: RunnerCredentials, toolbox: Toolbox | None, outbox: Outbox
) -> None:
    """Connect and run one session until the link drops."""
    async with websockets.connect(websocket_url(credentials.core_url)) as connection:
        transport = WebSocketTransport(connection)
        await run_session(transport, credentials, toolbox=toolbox, outbox=outbox)


async def run_forever(credentials: RunnerCredentials, toolbox: Toolbox | None = None) -> None:
    """Stay connected, reconnecting with backoff.

    One outbox serves every connection, so a step that outlives its link delivers its reply
    on the next one (pause on disconnect, ADR 0004).

    Raises:
        HandshakeRefusedError: the core refused this runner. Stop and tell the operator.
    """
    delay = FIRST_RETRY_SECONDS
    outbox = Outbox()
    while True:
        started = time.monotonic()
        try:
            await connect_once(credentials, toolbox, outbox)
        except (OSError, TransportClosedError, InvalidHandshake, ProtocolError) as error:
            logger.warning(f"Link to the core at {credentials.core_url} lost: {error}")
        if time.monotonic() - started > LONGEST_RETRY_SECONDS:
            delay = FIRST_RETRY_SECONDS
        logger.info(f"Reconnecting in {delay:.0f} seconds")
        await asyncio.sleep(delay)
        delay = min(delay * 2, LONGEST_RETRY_SECONDS)
