"""Scenario helpers for the core's MCP tools at the HTTP seam, with a runner on the other end.

Each scenario runs inside `async_to_sync` with an `AsyncClient`, so the MCP view runs on the
same event loop as the core gateway, as it does under uvicorn, and every database call runs
on the test thread inside the test transaction.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from asgiref.sync import async_to_sync
from django.contrib.auth.models import User
from django.test import AsyncClient, Client

from ops_desk.alerts.models import Alert
from runner.credentials import RunnerCredentials
from runner.session import handshake
from runner_protocol.messages import Refusal, ToolCall, ToolResult, decode, encode
from runner_protocol.transport import InMemoryTransport

FAKE_OUTPUT = '{"status":"success","data":{"resultType":"vector","result":[]}}'

type Reply = Callable[[ToolCall], ToolResult | Refusal]


def answer_with_output(call: ToolCall) -> ToolResult:
    return ToolResult(FAKE_OUTPUT, correlation_id=call.correlation_id)


class FakeRunner:
    """A runner that completes the handshake, records each tool call, and answers it."""

    def __init__(self, credentials: RunnerCredentials, reply: Reply = answer_with_output) -> None:
        self.credentials = credentials
        self.reply = reply
        self.calls: list[ToolCall] = []
        self.connected = asyncio.Event()

    async def serve(self, transport: InMemoryTransport) -> None:
        await handshake(transport, self.credentials)
        self.connected.set()
        while True:
            message = decode(await transport.receive())
            if isinstance(message, ToolCall):
                self.calls.append(message)
                await transport.send(encode(self.reply(message)))


def mcp_request(method: str, params: dict[str, object] | None = None) -> dict[str, object]:
    return {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}


def tool_call_request(tool: str, **arguments: str) -> dict[str, object]:
    return mcp_request("tools/call", {"name": tool, "arguments": arguments})


def run_with_runner(
    core_link: Callable, runner: FakeRunner, user: User, path: str, body: dict[str, object]
) -> object:
    """Connect `runner` to a core gateway, then POST `body` to `path` as `user`."""

    async def scenario() -> object:
        async with core_link() as link:
            serving = asyncio.create_task(runner.serve(link.runner_end))
            try:
                await asyncio.wait_for(runner.connected.wait(), timeout=5)
                return await post_as(user, path, body)
            finally:
                serving.cancel()

    return async_to_sync(scenario)()


async def post_as(user: User | None, path: str, body: dict[str, object]) -> object:
    async_client = AsyncClient()
    if user is not None:
        await async_client.aforce_login(user)
    return await async_client.post(path, body, content_type="application/json")


def tool_calls_on_alert(client: Client, user: User, alert: Alert) -> list[dict[str, object]]:
    """The tool call items on the alert timeline, as the alert API returns them."""
    client.force_login(user)
    timeline = client.get(f"/api/alerts/{alert.pk}/").json()["timeline"]
    return [item for item in timeline if item["kind"] == "tool_call"]


async def wait_for_runner_state(user: User, state: str) -> None:
    """Wait until the runner API shows the first runner in `state`, such as `online`."""
    async_client = AsyncClient()
    await async_client.aforce_login(user)
    async with asyncio.timeout(5):
        while True:
            runners = (await async_client.get("/api/runners/")).json()["runners"]
            if runners and runners[0]["state"] == state:
                return
            await asyncio.sleep(0.01)
