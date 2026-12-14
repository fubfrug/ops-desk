"""Draft runbook scenarios at the core's HTTP seam: an agent session opens a PR on an alert.

A fake runner on an in-memory link answers the way the real runner does. See `mcp_scenarios`
for how each scenario shares the gateway's event loop and test transaction.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from datetime import timedelta

from asgiref.sync import async_to_sync
from django.contrib.auth.models import User
from django.test import AsyncClient, Client
from mcp_scenarios import FakeRunner, tool_call_request

from ops_desk import clock
from ops_desk.agents.models import TRIAGE_SCOPES, AgentSession
from ops_desk.alerts.models import Alert
from runner_protocol.messages import ToolCall, ToolResult

FORGEJO = "https://git.floorwatch.test/floorwatch/infra"
DRAFT_URL = f"{FORGEJO}/src/branch/ops-desk/runbook-high-load-1a2b3c/runbooks/high-load.md"
MAIN_URL = f"{FORGEJO}/src/branch/main/runbooks/high-load.md"
PR_URL = f"{FORGEJO}/pulls/42"
OPENED = {
    "repository": "floorwatch/infra",
    "path": "runbooks/high-load.md",
    "number": 42,
    "pull_request_url": PR_URL,
    "branch": "ops-desk/runbook-high-load-1a2b3c",
    "base": "main",
    "draft_url": DRAFT_URL,
    "main_url": MAIN_URL,
}
OPEN_PR_ARGUMENTS = {
    "repository": "floorwatch/infra",
    "path": "runbooks/high-load.md",
    "title": "Runbook for HighLoad",
    "content": "# HighLoad\n\n1. Check `uptime`.\n",
}


def runner_that_opens_prs(call: ToolCall) -> ToolResult:
    return ToolResult(json.dumps(OPENED), correlation_id=call.correlation_id)


def session_token(alert: Alert) -> str:
    expires_at = clock.now() + timedelta(minutes=15)
    _session, token = AgentSession.start(
        alert=alert, scopes=TRIAGE_SCOPES, model="sonnet", expires_at=expires_at
    )
    return token


def open_pr_as_agent(core_link: Callable, runner: FakeRunner, alert: Alert) -> dict[str, object]:
    """Connect `runner`, then call `open_runbook_pr` on the alert as its agent session."""
    token = session_token(alert)
    body = tool_call_request("open_runbook_pr", **OPEN_PR_ARGUMENTS)

    async def scenario() -> dict[str, object]:
        async with core_link() as link:
            serving = asyncio.create_task(runner.serve(link.runner_end))
            try:
                await asyncio.wait_for(runner.connected.wait(), timeout=5)
                response = await AsyncClient().post(
                    f"/mcp/alerts/{alert.pk}/",
                    body,
                    content_type="application/json",
                    headers={"Authorization": f"Bearer {token}"},
                )
                return response.json()
            finally:
                serving.cancel()

    return async_to_sync(scenario)()


def runbook_on_alert(client: Client, user: User, alert: Alert) -> object:
    client.force_login(user)
    return client.get(f"/api/alerts/{alert.pk}/").json()["runbook"]


DEAD_RUNBOOK = f"{FORGEJO}/src/branch/main/runbooks/deleted.md"


def annotate(alert: Alert, runbook_url: str) -> Alert:
    alert.runbook_url = runbook_url
    alert.save(update_fields=["runbook_url"])
    return alert
