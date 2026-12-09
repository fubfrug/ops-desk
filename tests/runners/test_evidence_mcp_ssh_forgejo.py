"""The core's SSH and Forgejo MCP tools at the HTTP seam: listed, forwarded, logged on the alert.

See `mcp_scenarios` for how each scenario shares the gateway's event loop and test transaction.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path

from asgiref.sync import async_to_sync
from django.contrib.auth.models import User
from django.test import Client
from mcp_scenarios import (
    FakeRunner,
    mcp_request,
    post_as,
    run_with_runner,
    tool_call_request,
    tool_calls_on_alert,
    wait_for_runner_state,
)

from ops_desk.alerts.models import Alert
from runner.credentials import RunnerCredentials
from runner.session import run_session
from runner.ssh_backend import SshRequest
from runner.toolbox import load_toolbox


def test_tools_list_describes_the_ssh_and_forgejo_tools(
    staging_user: User, staging_alert: Alert
) -> None:
    path = f"/mcp/alerts/{staging_alert.pk}/"

    listed = async_to_sync(post_as)(staging_user, path, mcp_request("tools/list")).json()

    tools = {tool["name"]: tool for tool in listed["result"]["tools"]}
    assert tools["ssh"]["inputSchema"]["required"] == ["host", "command"]
    assert tools["forgejo_read"]["inputSchema"]["required"] == ["repository"]


def test_ssh_call_reaches_the_runner_and_appears_on_the_alert(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    staging_user: User,
    staging_alert: Alert,
    client: Client,
) -> None:
    runner = FakeRunner(staging_runner)
    body = tool_call_request("ssh", host="web-1", command="uptime")

    response = run_with_runner(
        core_link, runner, staging_user, f"/mcp/alerts/{staging_alert.pk}/", body
    )

    assert response.json()["result"]["isError"] is False
    [call] = runner.calls
    assert (call.tool, call.arguments) == ("ssh", {"host": "web-1", "command": "uptime"})
    [logged] = tool_calls_on_alert(client, staging_user, staging_alert)
    assert (logged["tool"], logged["status"]) == ("ssh", "completed")
    assert logged["arguments"] == {"host": "web-1", "command": "uptime"}


def test_forgejo_call_reaches_the_runner_and_appears_on_the_alert(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    staging_user: User,
    staging_alert: Alert,
    client: Client,
) -> None:
    runner = FakeRunner(staging_runner)
    body = tool_call_request("forgejo_read", repository="floorwatch/infra", path="runbooks")

    run_with_runner(core_link, runner, staging_user, f"/mcp/alerts/{staging_alert.pk}/", body)

    [call] = runner.calls
    assert call.tool == "forgejo_read"
    [logged] = tool_calls_on_alert(client, staging_user, staging_alert)
    assert (logged["tool"], logged["status"]) == ("forgejo_read", "completed")
    assert logged["arguments"] == {"repository": "floorwatch/infra", "path": "runbooks"}


class RefusingSsh:
    def run(self, request: SshRequest) -> str:
        raise AssertionError("the policy should have refused before any SSH connection")


def test_real_runner_refuses_a_host_outside_its_policy_and_the_alert_shows_it(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    staging_user: User,
    staging_alert: Alert,
    client: Client,
    tmp_path: Path,
) -> None:
    (tmp_path / "policy.toml").write_text(
        'allowed_tools = ["ssh"]\n[credentials.ssh]\nhosts = ["web-1"]\n'
    )
    (tmp_path / "held.toml").write_text(
        '[ssh]\nendpoint = "ops-desk-ro"\nprivate_key = "test-key-9c1e"\n'
    )
    toolbox = load_toolbox(tmp_path / "policy.toml", tmp_path / "held.toml", ssh=RefusingSsh())
    body = tool_call_request("ssh", host="db-1", command="uptime")

    async def scenario() -> object:
        async with core_link() as link:
            session = asyncio.create_task(run_session(link.runner_end, staging_runner, 60, toolbox))
            try:
                await wait_for_runner_state(staging_user, "online")
                return await post_as(staging_user, f"/mcp/alerts/{staging_alert.pk}/", body)
            finally:
                session.cancel()

    response = async_to_sync(scenario)()

    assert response.json()["result"]["isError"] is True
    [logged] = tool_calls_on_alert(client, staging_user, staging_alert)
    assert logged["status"] == "refused"
    assert "may not reach host db-1" in logged["output"]
