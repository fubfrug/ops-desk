"""The runner session after the handshake, driven by a scripted core over an in-memory link."""

from __future__ import annotations

import asyncio

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from runner.credentials import RunnerCredentials
from runner.session import run_session
from runner_protocol.messages import (
    Challenge,
    Heartbeat,
    Hello,
    Refusal,
    ToolCall,
    Welcome,
    decode,
    encode,
)
from runner_protocol.transport import InMemoryTransport, memory_transport_pair

CREDENTIALS = RunnerCredentials("12", "http://core.test", Ed25519PrivateKey.generate())


async def welcome_runner(core_end: InMemoryTransport) -> None:
    """Play the core's side of the handshake without checking the signature."""
    await core_end.send(encode(Challenge(nonce="nonce")))
    hello = decode(await core_end.receive())
    assert isinstance(hello, Hello)
    await core_end.send(encode(Welcome(hello.protocol_version, None, hello.correlation_id)))


async def next_non_heartbeat(core_end: InMemoryTransport) -> object:
    while True:
        message = decode(await core_end.receive())
        if not isinstance(message, Heartbeat):
            return message


async def run_against_script(script: object) -> object:
    core_end, runner_end = memory_transport_pair()
    session = asyncio.create_task(run_session(runner_end, CREDENTIALS, heartbeat_interval=0.01))
    try:
        async with asyncio.timeout(5):
            await welcome_runner(core_end)
            return await script(core_end)
    finally:
        await core_end.close("script finished")
        with pytest.raises(Exception, match="script finished"):
            await session


def test_runner_sends_heartbeats_after_the_welcome() -> None:
    async def script(core_end: InMemoryTransport) -> list[object]:
        return [decode(await core_end.receive()) for _ in range(3)]

    received = asyncio.run(run_against_script(script))

    assert all(isinstance(message, Heartbeat) for message in received)
    assert len({message.correlation_id for message in received}) == 3


def test_runner_refuses_a_tool_call_it_cannot_run_with_the_same_correlation_id() -> None:
    async def script(core_end: InMemoryTransport) -> object:
        call = ToolCall(tool="promql", arguments={"query": "up"}, correlation_id="call-1")
        await core_end.send(encode(call))
        return await next_non_heartbeat(core_end)

    reply = asyncio.run(run_against_script(script))

    assert isinstance(reply, Refusal)
    assert reply.correlation_id == "call-1"
    assert "promql" in reply.reason
