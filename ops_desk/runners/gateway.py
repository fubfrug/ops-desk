"""The core end of the runner protocol: admit a runner, then serve its connection.

`serve_runner` runs over any `Transport`. The ASGI WebSocket adapter calls it in production,
and tests call it over an in-memory pair. The runner always opens the connection; the core
never connects in (ADR 0004).
"""

from __future__ import annotations

import asyncio
import logging
import secrets
from collections.abc import Awaitable, Callable
from functools import wraps

from asgiref.sync import sync_to_async
from django.db import close_old_connections, connection

from ops_desk.evidence.tool_runs import record_late_reply
from ops_desk.runners.connections import RunnerConnection, ToolReply, open_connections
from ops_desk.runners.lifecycle import (
    is_revoked,
    record_connect,
    record_disconnect,
    record_heartbeat,
    record_refusal,
)
from ops_desk.runners.models import ONLINE_GRACE, Runner
from ops_desk.runners.versions import judge_version
from runner_protocol.messages import (
    PROTOCOL_VERSION,
    Challenge,
    Heartbeat,
    Hello,
    ProtocolError,
    Refusal,
    ToolError,
    ToolResult,
    Welcome,
    decode,
    encode,
)
from runner_protocol.signing import hello_signature_is_valid
from runner_protocol.transport import Transport, TransportClosedError

logger = logging.getLogger(__name__)


class AdmissionRefusedError(Exception):
    """The hello is refused. The message is the reason sent to the runner."""


def database_call[**Params, Result](
    function: Callable[Params, Result],
) -> Callable[Params, Awaitable[Result]]:
    """Run `function` off the event loop, then release the database connection.

    Django closes connections at the end of each HTTP request. A WebSocket lives far longer,
    so each database call here closes its connection the same way. Inside an open atomic
    block (tests run inside one) the block's owner manages the connection instead.
    """

    @wraps(function)
    def run_and_release(*args: Params.args, **kwargs: Params.kwargs) -> Result:
        try:
            return function(*args, **kwargs)
        finally:
            if not connection.in_atomic_block:
                close_old_connections()

    return sync_to_async(run_and_release)


async def serve_runner(transport: Transport, current_version: int = PROTOCOL_VERSION) -> None:
    """Run one runner connection until it closes. Never raises for a misbehaving peer."""
    challenge = Challenge(nonce=secrets.token_urlsafe(32))
    try:
        await transport.send(encode(challenge))
        hello = await receive_hello(transport)
    except TransportClosedError:
        return
    except ProtocolError as error:
        await refuse(transport, challenge.correlation_id, f"protocol error: {error}")
        return
    try:
        runner, warning = await database_call(admit)(hello, challenge.nonce, current_version)
    except AdmissionRefusedError as error:
        await refuse(transport, hello.correlation_id, str(error))
        return
    await serve_admitted(transport, runner, hello, warning)


async def receive_hello(transport: Transport) -> Hello:
    message = decode(await transport.receive())
    if not isinstance(message, Hello):
        raise ProtocolError(f"expected hello, got {message.TYPE}")
    return message


def admit(hello: Hello, nonce: str, current_version: int) -> tuple[Runner, str | None]:
    """Check identity, then revocation, then version. Return the runner and any warning.

    The signature is checked before revocation, so only the key holder learns that a runner
    is revoked.
    """
    runner = find_runner(hello.runner_id)
    signed = hello_signature_is_valid(
        runner.public_key, hello.signature, nonce, hello.runner_id, hello.protocol_version
    )
    if not signed:
        raise AdmissionRefusedError("hello signature does not verify")
    if runner.revoked_at is not None:
        raise AdmissionRefusedError("runner is revoked")
    verdict = judge_version(hello.protocol_version, current_version)
    if not verdict.accepted:
        record_refusal(runner, hello.protocol_version, verdict.reason)
        raise AdmissionRefusedError(verdict.reason)
    record_connect(runner, hello.protocol_version, hello.runner_version, verdict.warning)
    return runner, verdict.warning


def find_runner(runner_id: str) -> Runner:
    runner = None
    if runner_id.isdigit():
        runner = Runner.objects.select_related("environment").filter(pk=int(runner_id)).first()
    if runner is None:
        raise AdmissionRefusedError("unknown runner")
    return runner


async def serve_admitted(
    transport: Transport, runner: Runner, hello: Hello, warning: str | None
) -> None:
    connection = open_connections.add(runner.pk, transport)
    close_reason = "connection closed"
    try:
        # A revoke that landed between admission and registration found nothing to drop.
        if await database_call(is_revoked)(runner):
            close_reason = "runner revoked"
            await transport.close(close_reason)
            return
        welcome = Welcome(hello.protocol_version, warning, correlation_id=hello.correlation_id)
        await transport.send(encode(welcome))
        close_reason = await answer_until_closed(connection, runner)
    finally:
        # Calls in flight keep waiting: the runner delivers held replies when it reconnects.
        open_connections.remove(runner.pk, connection)
        await database_call(record_disconnect)(runner, close_reason)


async def answer_until_closed(connection: RunnerConnection, runner: Runner) -> str:
    """Answer the runner's frames until the link closes or goes quiet. Return why it ended."""
    transport = connection.transport
    while True:
        try:
            async with asyncio.timeout(ONLINE_GRACE.total_seconds()):
                text = await transport.receive()
        except TransportClosedError as closed:
            return str(closed) or "connection closed"
        except TimeoutError:
            await transport.close("no heartbeat")
            return "no heartbeat"
        await answer(connection, runner, text)


async def answer(connection: RunnerConnection, runner: Runner, text: str) -> None:
    transport = connection.transport
    try:
        message = decode(text)
    except ProtocolError as error:
        await send_quietly(transport, Refusal(f"protocol error: {error}", correlation_id=""))
        return
    if isinstance(message, Heartbeat):
        await database_call(record_heartbeat)(runner)
        await send_quietly(transport, Heartbeat(correlation_id=message.correlation_id))
        return
    if isinstance(message, ToolResult | ToolError | Refusal) and await settle(
        connection, runner, message
    ):
        return
    logger.info(f"Runner {runner.pk} sent unexpected {message.TYPE}; refusing it")
    reason = f"unexpected {message.TYPE}"
    await send_quietly(transport, Refusal(reason, correlation_id=message.correlation_id))


async def settle(connection: RunnerConnection, runner: Runner, reply: ToolReply) -> bool:
    """Hand the reply to the call waiting for it, or record it late. False if neither fits."""
    if connection.settle(reply):
        return True
    return await database_call(record_late_reply)(runner, reply)


async def refuse(transport: Transport, correlation_id: str, reason: str) -> None:
    logger.warning(f"Refusing runner connection: {reason}")
    await send_quietly(transport, Refusal(reason, correlation_id=correlation_id))
    await transport.close(reason)


async def send_quietly(transport: Transport, message: Refusal | Heartbeat) -> None:
    """Send, ignoring a link that closed meanwhile; the receive loop notices the close."""
    try:
        await transport.send(encode(message))
    except TransportClosedError:
        return
