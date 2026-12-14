"""Tool calls across a dropped runner link, at the core's HTTP seam with a real runner.

The agent's MCP call is in flight when the link drops. The runner finishes the step, holds the
reply, and reconnects. The core shows the runner offline meanwhile, and records the reply on
the alert when it arrives: on the waiting call if it still waits, or later on the record.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest
from asgiref.sync import async_to_sync, sync_to_async
from django.contrib.auth.models import User
from django.test import Client
from mcp_scenarios import post_as, tool_call_request, tool_calls_on_alert, wait_for_runner_state

from ops_desk.alerts.models import Alert
from runner.credentials import RunnerCredentials
from runner.outbox import Outbox
from runner.session import run_session
from runner.ssh_backend import SshRequest
from runner.toolbox import Toolbox, load_toolbox

POLICY = 'allowed_tools = ["ssh"]\n[credentials.ssh]\nhosts = ["web-1"]\n'
HELD_CREDENTIALS = '[ssh]\nendpoint = "ops-desk-ro"\nprivate_key = "held-key-41d0"\n'
UPTIME_CALL = tool_call_request("ssh", host="web-1", command="uptime")


class SlowSsh:
    """Blocks each request until the test releases it, so the link can drop mid-step."""

    def __init__(self) -> None:
        self.started = threading.Event()
        self.release = threading.Event()

    def run(self, request: SshRequest) -> str:
        self.started.set()
        self.release.wait(timeout=5)
        return "up 3 days"


@pytest.fixture
def ssh() -> SlowSsh:
    return SlowSsh()


@pytest.fixture
def toolbox(tmp_path: Path, ssh: SlowSsh) -> Toolbox:
    (tmp_path / "policy.toml").write_text(POLICY)
    (tmp_path / "held.toml").write_text(HELD_CREDENTIALS)
    return load_toolbox(tmp_path / "policy.toml", tmp_path / "held.toml", ssh=ssh)


class DroppingRunner:
    """A real runner process whose link to the core drops while an SSH step runs."""

    def __init__(
        self, core_link: Callable, credentials: RunnerCredentials, ssh: SlowSsh, toolbox: Toolbox
    ) -> None:
        self.core_link = core_link
        self.credentials = credentials
        self.ssh = ssh
        self.toolbox = toolbox
        self.outbox = Outbox()

    async def connect(self) -> Callable[[], Awaitable[None]]:
        """Open a core link with a runner session on it. Return a function that drops it."""
        context = self.core_link()
        link = await context.__aenter__()
        session = asyncio.create_task(
            run_session(link.runner_end, self.credentials, 60, self.toolbox, self.outbox)
        )

        async def drop() -> None:
            await context.__aexit__(None, None, None)
            session.cancel()

        return drop

    async def call_then_drop(self, user: User, alert: Alert) -> asyncio.Task[object]:
        """Start the agent's MCP call, and drop the link once the SSH step is running."""
        drop = await self.connect()
        await wait_for_runner_state(user, "online")
        mcp_call = asyncio.create_task(post_as(user, f"/mcp/alerts/{alert.pk}/", UPTIME_CALL))
        await asyncio.to_thread(self.ssh.started.wait, 5)
        await drop()
        return mcp_call

    async def finish_step_and_reconnect(self) -> Callable[[], Awaitable[None]]:
        """Let the step finish while offline, wait until its reply is held, then reconnect."""
        self.ssh.release.set()
        while not self.outbox.held:
            await asyncio.sleep(0.01)
        return await self.connect()


async def alert_tool_calls(client: Client, alert: Alert) -> list[dict[str, object]]:
    response = await sync_to_async(client.get)(f"/api/alerts/{alert.pk}/")
    return [item for item in response.json()["timeline"] if item["kind"] == "tool_call"]


def test_reply_held_across_a_drop_completes_the_waiting_call_and_the_runner_shows_offline(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    staging_user: User,
    staging_alert: Alert,
    client: Client,
    ssh: SlowSsh,
    toolbox: Toolbox,
) -> None:
    runner = DroppingRunner(core_link, staging_runner, ssh, toolbox)

    async def scenario() -> object:
        mcp_call = await runner.call_then_drop(staging_user, staging_alert)
        await wait_for_runner_state(staging_user, "offline")
        drop = await runner.finish_step_and_reconnect()
        try:
            return await asyncio.wait_for(mcp_call, timeout=5)
        finally:
            await drop()

    response = async_to_sync(scenario)()

    assert response.json()["result"] == {
        "content": [{"type": "text", "text": "up 3 days"}],
        "isError": False,
    }
    [logged] = tool_calls_on_alert(client, staging_user, staging_alert)
    assert (logged["tool"], logged["status"], logged["output"]) == ("ssh", "completed", "up 3 days")


def test_reply_after_the_core_stopped_waiting_replaces_the_timed_out_record(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    staging_user: User,
    staging_alert: Alert,
    client: Client,
    ssh: SlowSsh,
    toolbox: Toolbox,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("ops_desk.runners.tool_calls.TOOL_CALL_TIMEOUT_SECONDS", 0.2)
    client.force_login(staging_user)
    runner = DroppingRunner(core_link, staging_runner, ssh, toolbox)

    async def scenario() -> tuple[object, list[dict[str, object]]]:
        response = await (await runner.call_then_drop(staging_user, staging_alert))
        timed_out = await alert_tool_calls(client, staging_alert)
        drop = await runner.finish_step_and_reconnect()
        try:
            async with asyncio.timeout(5):
                while (await alert_tool_calls(client, staging_alert))[0]["status"] != "completed":
                    await asyncio.sleep(0.01)
        finally:
            await drop()
        return response, timed_out

    response, timed_out = async_to_sync(scenario)()

    result = response.json()["result"]
    assert "did not answer" in result["content"][0]["text"]
    assert timed_out[0]["status"] == "timed_out"
    [logged] = tool_calls_on_alert(client, staging_user, staging_alert)
    assert (logged["status"], logged["output"]) == ("completed", "up 3 days")
    entries = client.get("/api/audit/").json()["entries"]
    [late] = [entry for entry in entries if entry["payload"].get("late")]
    assert late["action"] == "alert.tool_result"
    assert (late["actor_type"], late["actor_id"]) == ("runner", staging_runner.runner_id)
