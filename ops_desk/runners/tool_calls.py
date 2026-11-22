"""Send a tool call to an environment's runner and wait for its reply.

The caller has already checked scope. This module only finds the connected runner for the
environment and carries the call over that runner's open connection (ADR 0004, ADR 0011).
"""

from __future__ import annotations

import asyncio

from ops_desk.runners.connections import (
    RunnerTimeoutError,
    RunnerUnavailableError,
    open_connections,
)
from ops_desk.runners.models import Runner
from ops_desk.tenancy.identity import Identity
from ops_desk.tenancy.scoping import scoped
from runner_protocol.messages import ToolCall, ToolReply

# How long the core waits for a runner's reply. The runner's own backend timeouts are shorter.
TOOL_CALL_TIMEOUT_SECONDS = 60.0


def connected_runner_id(identity: Identity, environment_id: int) -> int | None:
    """A non-revoked runner of the environment with an open connection in this process.

    A runner belongs to exactly one environment, so a runner of another environment can never
    be chosen.
    """
    candidates = scoped(
        Runner.objects.filter(environment_id=environment_id, revoked_at__isnull=True), identity
    )
    for runner_id in candidates.order_by("-last_seen_at").values_list("pk", flat=True):
        if open_connections.get(runner_id) is not None:
            return runner_id
    return None


async def forward_tool_call(
    runner_id: int, call: ToolCall, timeout: float | None = None
) -> ToolReply:
    """Send `call` to the runner and return its reply: a result, an error, or a refusal.

    Works from any event loop. Under uvicorn the view and the connection share one loop; if
    they differ, the call runs on the connection's loop.

    Raises:
        RunnerUnavailableError: the runner is not connected, or the call could not be sent.
        RunnerTimeoutError: no reply in time. The runner may still deliver it later.
    """
    timeout = timeout or TOOL_CALL_TIMEOUT_SECONDS
    connection = open_connections.get(runner_id)
    if connection is None:
        raise RunnerUnavailableError(f"runner {runner_id} is not connected")
    try:
        if connection.loop is asyncio.get_running_loop():
            return await connection.call(call, timeout)
        running = asyncio.run_coroutine_threadsafe(connection.call(call, timeout), connection.loop)
        return await asyncio.wrap_future(running)
    except TimeoutError as error:
        message = f"runner {runner_id} did not answer within {timeout:.0f} seconds"
        raise RunnerTimeoutError(message) from error
