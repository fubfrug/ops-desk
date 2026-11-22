"""The core's PromQL MCP tool at the HTTP seam: scope, forwarding to the runner, and the case log.

Each scenario runs inside `async_to_sync` with an `AsyncClient`, so the MCP view runs on the
same event loop as the core gateway, as it does under uvicorn, and every database call runs
on the test thread inside the test transaction.
"""

from __future__ import annotations

import asyncio
import html
from collections.abc import Callable
from pathlib import Path

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth.models import User
from django.test import AsyncClient, Client

from ops_desk.cases.models import Case
from ops_desk.tenancy.models import Environment
from runner.credentials import RunnerCredentials
from runner.evidence_backends import PromqlRequest
from runner.session import handshake, run_session
from runner.toolbox import load_toolbox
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


def promql_call(query: str = "up", **arguments: str) -> dict[str, object]:
    return mcp_request("tools/call", {"name": "promql", "arguments": {"query": query, **arguments}})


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


@pytest.fixture
def staging_case(staging: Environment) -> Case:
    return Case.objects.create(
        environment=staging, title="HighLoad on web-1", alert_name="HighLoad"
    )


@pytest.fixture
def production_case(production: Environment) -> Case:
    return Case.objects.create(environment=production, title="DiskFull on db-1")


def tool_calls_on_case(client: Client, user: User, case: Case) -> list[dict[str, object]]:
    """The tool call items on the case timeline, as the case API returns them."""
    client.force_login(user)
    timeline = client.get(f"/api/cases/{case.pk}/").json()["timeline"]
    return [item for item in timeline if item["kind"] == "tool_call"]


def test_scoped_promql_call_reaches_the_runner_and_appears_on_the_case(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    staging_user: User,
    staging_case: Case,
    client: Client,
) -> None:
    runner = FakeRunner(staging_runner)
    path = f"/mcp/cases/{staging_case.pk}/"

    response = run_with_runner(core_link, runner, staging_user, path, promql_call("up"))

    assert response.status_code == 200
    result = response.json()["result"]
    assert result == {"content": [{"type": "text", "text": FAKE_OUTPUT}], "isError": False}
    [call] = runner.calls
    assert (call.tool, call.arguments) == ("promql", {"query": "up"})
    [logged] = tool_calls_on_case(client, staging_user, staging_case)
    assert logged["tool"] == "promql"
    assert logged["arguments"] == {"query": "up"}
    assert logged["status"] == "completed"
    assert logged["output"] == FAKE_OUTPUT
    assert logged["actor"] == {"type": "user", "id": str(staging_user.pk)}
    assert html.escape(FAKE_OUTPUT) in client.get(f"/cases/{staging_case.pk}/").content.decode()


def test_tool_call_and_result_are_in_the_audit_log(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    staging_user: User,
    staging_case: Case,
    client: Client,
) -> None:
    path = f"/mcp/cases/{staging_case.pk}/"
    run_with_runner(core_link, FakeRunner(staging_runner), staging_user, path, promql_call())

    client.force_login(staging_user)
    entries = client.get("/api/audit/").json()["entries"]
    actions = [entry["action"] for entry in entries if entry["target"]["type"] == "case"]
    assert "case.tool_call" in actions
    assert "case.tool_result" in actions


def test_runner_refusal_is_returned_as_an_error_and_logged_on_the_case(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    staging_user: User,
    staging_case: Case,
    client: Client,
) -> None:
    def refuse(call: ToolCall) -> Refusal:
        return Refusal("tool 'promql' is not allowed", correlation_id=call.correlation_id)

    path = f"/mcp/cases/{staging_case.pk}/"
    response = run_with_runner(
        core_link, FakeRunner(staging_runner, refuse), staging_user, path, promql_call()
    )

    result = response.json()["result"]
    assert result["isError"] is True
    assert "refused" in result["content"][0]["text"]
    [logged] = tool_calls_on_case(client, staging_user, staging_case)
    assert logged["status"] == "refused"
    assert logged["output"] == "tool 'promql' is not allowed"


def test_case_in_another_environment_is_not_found_and_nothing_is_forwarded(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    production_user: User,
    staging_case: Case,
    staging_user: User,
    client: Client,
) -> None:
    runner = FakeRunner(staging_runner)
    path = f"/mcp/cases/{staging_case.pk}/"

    response = run_with_runner(core_link, runner, production_user, path, promql_call())

    assert response.status_code == 404
    assert runner.calls == []
    assert tool_calls_on_case(client, staging_user, staging_case) == []


def test_runner_of_another_environment_never_serves_the_call(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    production_user: User,
    production_case: Case,
    client: Client,
) -> None:
    runner = FakeRunner(staging_runner)
    path = f"/mcp/cases/{production_case.pk}/"

    response = run_with_runner(core_link, runner, production_user, path, promql_call())

    result = response.json()["result"]
    assert result["isError"] is True
    assert "no runner is connected" in result["content"][0]["text"]
    assert runner.calls == []
    [logged] = tool_calls_on_case(client, production_user, production_case)
    assert logged["status"] == "failed"


def test_unauthenticated_request_is_refused(staging_case: Case) -> None:
    response = async_to_sync(post_as)(None, f"/mcp/cases/{staging_case.pk}/", promql_call())

    assert response.status_code == 401


def test_initialize_and_tools_list_describe_the_promql_tool(
    staging_user: User, staging_case: Case
) -> None:
    path = f"/mcp/cases/{staging_case.pk}/"
    initialize = mcp_request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}})

    initialized = async_to_sync(post_as)(staging_user, path, initialize).json()["result"]
    listed = async_to_sync(post_as)(staging_user, path, mcp_request("tools/list")).json()

    assert initialized["protocolVersion"] == "2025-06-18"
    assert "tools" in initialized["capabilities"]
    [tool] = listed["result"]["tools"]
    assert tool["name"] == "promql"
    assert tool["inputSchema"]["required"] == ["query"]


def test_unknown_tool_is_a_json_rpc_error(staging_user: User, staging_case: Case) -> None:
    body = mcp_request("tools/call", {"name": "shell", "arguments": {}})

    response = async_to_sync(post_as)(staging_user, f"/mcp/cases/{staging_case.pk}/", body)

    assert response.json()["error"]["code"] == -32602


class PolicyTestPrometheus:
    def query(self, request: PromqlRequest) -> str:
        raise AssertionError("the policy should have refused before any request")


def test_real_runner_policy_refusal_is_logged_on_the_case(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    staging_user: User,
    staging_case: Case,
    client: Client,
    tmp_path: Path,
) -> None:
    (tmp_path / "policy.toml").write_text("allowed_tools = []\n")
    toolbox = load_toolbox(
        tmp_path / "policy.toml", tmp_path / "none.toml", prometheus=PolicyTestPrometheus()
    )

    async def scenario() -> object:
        async with core_link() as link:
            session = asyncio.create_task(run_session(link.runner_end, staging_runner, 60, toolbox))
            try:
                await wait_until_online(client, staging_user)
                path = f"/mcp/cases/{staging_case.pk}/"
                return await post_as(staging_user, path, promql_call())
            finally:
                session.cancel()

    response = async_to_sync(scenario)()

    assert response.json()["result"]["isError"] is True
    [logged] = tool_calls_on_case(client, staging_user, staging_case)
    assert logged["status"] == "refused"
    assert "not allowed by the local policy" in logged["output"]


async def wait_until_online(client: Client, user: User) -> None:
    """Wait until the gateway registers the runner, as the runner page reports it."""
    async_client = AsyncClient()
    await async_client.aforce_login(user)
    async with asyncio.timeout(5):
        while True:
            runners = (await async_client.get("/api/runners/")).json()["runners"]
            if runners and runners[0]["state"] == "online":
                return
            await asyncio.sleep(0.01)
