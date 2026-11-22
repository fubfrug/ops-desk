"""A scripted core for runner-side tests: play the core's end of the protocol by hand.

The core's handshake here skips the signature check, so the runner under test needs no
enrolled identity in the database.
"""

from __future__ import annotations

import asyncio

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from runner.credentials import RunnerCredentials
from runner.outbox import Outbox
from runner.session import run_session
from runner.toolbox import Toolbox
from runner_protocol.messages import (
    Challenge,
    Heartbeat,
    Hello,
    Message,
    ToolCall,
    Welcome,
    decode,
    encode,
)
from runner_protocol.transport import InMemoryTransport, memory_transport_pair

CREDENTIALS = RunnerCredentials("12", "http://core.test", Ed25519PrivateKey.generate())


async def welcome_runner(core_end: InMemoryTransport) -> None:
    await core_end.send(encode(Challenge(nonce="nonce")))
    hello = decode(await core_end.receive())
    assert isinstance(hello, Hello)
    await core_end.send(encode(Welcome(hello.protocol_version, None, hello.correlation_id)))


async def next_non_heartbeat(core_end: InMemoryTransport) -> Message:
    while True:
        message = decode(await core_end.receive())
        if not isinstance(message, Heartbeat):
            return message


class RunnerUnderTest:
    """One runner process: a toolbox and an outbox that outlive each connection."""

    def __init__(self, toolbox: Toolbox) -> None:
        self.toolbox = toolbox
        self.outbox = Outbox()
        self.session: asyncio.Task[None] | None = None

    async def connect(self) -> InMemoryTransport:
        """Start a session on a new link, play the handshake, and return the core's end."""
        core_end, runner_end = memory_transport_pair()
        self.session = asyncio.create_task(
            run_session(runner_end, CREDENTIALS, 60, self.toolbox, self.outbox)
        )
        await welcome_runner(core_end)
        return core_end

    async def disconnect(self, core_end: InMemoryTransport) -> None:
        """Drop the link as the network would, and wait for the session to end."""
        await core_end.close("link dropped")
        assert self.session is not None
        with pytest.raises(Exception, match="link dropped"):
            await self.session


def call_runner(toolbox: Toolbox, call: ToolCall) -> Message:
    """Send one tool call to a runner session and return its reply."""

    async def scenario() -> Message:
        runner = RunnerUnderTest(toolbox)
        async with asyncio.timeout(5):
            core_end = await runner.connect()
            await core_end.send(encode(call))
            reply = await next_non_heartbeat(core_end)
            await runner.disconnect(core_end)
            return reply

    return asyncio.run(scenario())
