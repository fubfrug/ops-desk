"""The core's PromQL MCP tool at the HTTP seam: scope, forwarding to the runner, and the alert log.

See `mcp_scenarios` for how each scenario shares the gateway's event loop and test transaction.
"""

from __future__ import annotations

import asyncio
import html
from collections.abc import Callable
from pathlib import Path

from asgiref.sync import async_to_sync
from django.contrib.auth.models import User
from django.test import Client
from mcp_scenarios import (
    FAKE_OUTPUT,
    FakeRunner,
    mcp_request,
    post_as,
    run_with_runner,
    tool_call_request,
    tool_calls_on_alert,
    wait_for_runner_state,
)

from ops_desk.alerts.models import Alert
from ops_desk.tenancy.models import EnvironmentRole, Role
from runner.credentials import RunnerCredentials
from runner.evidence_backends import PromqlRequest
from runner.session import run_session
from runner.toolbox import load_toolbox
from runner_protocol.messages import Refusal, ToolCall


def promql_call(query: str = "up", **arguments: str) -> dict[str, object]:
    return tool_call_request("promql", query=query, **arguments)


def test_scoped_promql_call_reaches_the_runner_and_appears_on_the_alert(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    staging_user: User,
    staging_alert: Alert,
    client: Client,
) -> None:
    runner = FakeRunner(staging_runner)
    path = f"/mcp/alerts/{staging_alert.pk}/"

    response = run_with_runner(core_link, runner, staging_user, path, promql_call("up"))

    assert response.status_code == 200
    result = response.json()["result"]
    assert result == {"content": [{"type": "text", "text": FAKE_OUTPUT}], "isError": False}
    [call] = runner.calls
    assert (call.tool, call.arguments) == ("promql", {"query": "up"})
    [logged] = tool_calls_on_alert(client, staging_user, staging_alert)
    assert logged["tool"] == "promql"
    assert logged["arguments"] == {"query": "up"}
    assert logged["status"] == "completed"
    assert logged["output"] == FAKE_OUTPUT
    assert logged["actor"] == {"type": "user", "id": str(staging_user.pk)}
    assert html.escape(FAKE_OUTPUT) in client.get(f"/alerts/{staging_alert.pk}/").content.decode()


def test_tool_call_and_result_are_in_the_audit_log(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    staging_user: User,
    staging_alert: Alert,
    client: Client,
) -> None:
    path = f"/mcp/alerts/{staging_alert.pk}/"
    run_with_runner(core_link, FakeRunner(staging_runner), staging_user, path, promql_call())

    client.force_login(staging_user)
    entries = client.get("/api/audit/").json()["entries"]
    actions = [entry["action"] for entry in entries if entry["target"]["type"] == "alert"]
    assert "alert.tool_call" in actions
    assert "alert.tool_result" in actions


def test_runner_refusal_is_returned_as_an_error_and_logged_on_the_alert(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    staging_user: User,
    staging_alert: Alert,
    client: Client,
) -> None:
    def refuse(call: ToolCall) -> Refusal:
        return Refusal("tool 'promql' is not allowed", correlation_id=call.correlation_id)

    path = f"/mcp/alerts/{staging_alert.pk}/"
    response = run_with_runner(
        core_link, FakeRunner(staging_runner, refuse), staging_user, path, promql_call()
    )

    result = response.json()["result"]
    assert result["isError"] is True
    assert "refused" in result["content"][0]["text"]
    [logged] = tool_calls_on_alert(client, staging_user, staging_alert)
    assert logged["status"] == "refused"
    assert logged["output"] == "tool 'promql' is not allowed"


def test_a_viewer_may_not_call_an_evidence_tool(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    staging_user: User,
    staging_alert: Alert,
    client: Client,
) -> None:
    """Story 54 gives evidence tools to the agent. A viewer may read the alert, not run tools."""
    EnvironmentRole.objects.filter(user=staging_user).update(role=Role.VIEWER)
    runner = FakeRunner(staging_runner)
    path = f"/mcp/alerts/{staging_alert.pk}/"

    response = run_with_runner(core_link, runner, staging_user, path, promql_call())

    assert "may not call promql" in response.json()["error"]["message"]
    assert runner.calls == []
    assert tool_calls_on_alert(client, staging_user, staging_alert) == []


def test_alert_in_another_environment_is_not_found_and_nothing_is_forwarded(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    production_user: User,
    staging_alert: Alert,
    staging_user: User,
    client: Client,
) -> None:
    runner = FakeRunner(staging_runner)
    path = f"/mcp/alerts/{staging_alert.pk}/"

    response = run_with_runner(core_link, runner, production_user, path, promql_call())

    assert response.status_code == 404
    assert runner.calls == []
    assert tool_calls_on_alert(client, staging_user, staging_alert) == []


def test_runner_of_another_environment_never_serves_the_call(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    production_user: User,
    production_alert: Alert,
    client: Client,
) -> None:
    runner = FakeRunner(staging_runner)
    path = f"/mcp/alerts/{production_alert.pk}/"

    response = run_with_runner(core_link, runner, production_user, path, promql_call())

    result = response.json()["result"]
    assert result["isError"] is True
    assert "no runner is connected" in result["content"][0]["text"]
    assert runner.calls == []
    [logged] = tool_calls_on_alert(client, production_user, production_alert)
    assert logged["status"] == "failed"


def test_unauthenticated_request_is_refused(staging_alert: Alert) -> None:
    response = async_to_sync(post_as)(None, f"/mcp/alerts/{staging_alert.pk}/", promql_call())

    assert response.status_code == 401


def test_initialize_and_tools_list_describe_the_promql_tool(
    staging_user: User, staging_alert: Alert
) -> None:
    path = f"/mcp/alerts/{staging_alert.pk}/"
    initialize = mcp_request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}})

    initialized = async_to_sync(post_as)(staging_user, path, initialize).json()["result"]
    listed = async_to_sync(post_as)(staging_user, path, mcp_request("tools/list")).json()

    assert initialized["protocolVersion"] == "2025-06-18"
    assert "tools" in initialized["capabilities"]
    tools = {tool["name"]: tool for tool in listed["result"]["tools"]}
    assert tools["promql"]["inputSchema"]["required"] == ["query"]


def test_unknown_tool_is_a_json_rpc_error(staging_user: User, staging_alert: Alert) -> None:
    body = mcp_request("tools/call", {"name": "shell", "arguments": {}})

    response = async_to_sync(post_as)(staging_user, f"/mcp/alerts/{staging_alert.pk}/", body)

    assert response.json()["error"]["code"] == -32602


class PolicyTestPrometheus:
    def query(self, request: PromqlRequest) -> str:
        raise AssertionError("the policy should have refused before any request")


def test_real_runner_policy_refusal_is_logged_on_the_alert(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    staging_user: User,
    staging_alert: Alert,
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
                await wait_for_runner_state(staging_user, "online")
                path = f"/mcp/alerts/{staging_alert.pk}/"
                return await post_as(staging_user, path, promql_call())
            finally:
                session.cancel()

    response = async_to_sync(scenario)()

    assert response.json()["result"]["isError"] is True
    [logged] = tool_calls_on_alert(client, staging_user, staging_alert)
    assert logged["status"] == "refused"
    assert "not allowed by the local policy" in logged["output"]
