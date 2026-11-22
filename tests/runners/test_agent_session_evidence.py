"""An agent session calls the PromQL MCP tool with its bearer token, through a connected runner.

Like `test_evidence_mcp_tool.py`, each scenario runs inside `async_to_sync` with an
`AsyncClient`, so the MCP view shares the core gateway's event loop.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import timedelta

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth.models import User
from django.test import AsyncClient, Client
from test_evidence_mcp_tool import FakeRunner, promql_call, tool_calls_on_case

from ops_desk import clock
from ops_desk.agents.models import TRIAGE_SCOPES, AgentSession
from ops_desk.cases.models import Case
from ops_desk.tenancy.models import Environment
from runner.credentials import RunnerCredentials


@pytest.fixture
def staging_case(staging: Environment) -> Case:
    return Case.objects.create(environment=staging, title="HighLoad on web-1")


def start_session(case: Case) -> tuple[AgentSession, str]:
    expires_at = clock.now() + timedelta(minutes=15)
    return AgentSession.start(
        case=case, scopes=TRIAGE_SCOPES, model="sonnet", expires_at=expires_at
    )


async def post_with_token(path: str, token: str, body: dict[str, object]) -> object:
    async_client = AsyncClient(enforce_csrf_checks=True)
    headers = {"Authorization": f"Bearer {token}"}
    return await async_client.post(path, body, content_type="application/json", headers=headers)


def test_an_agent_session_tool_call_reaches_the_runner_and_names_the_session(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    staging_user: User,
    staging_case: Case,
    client: Client,
) -> None:
    session, token = start_session(staging_case)
    runner = FakeRunner(staging_runner)

    async def scenario() -> object:
        async with core_link() as link:
            serving = asyncio.create_task(runner.serve(link.runner_end))
            try:
                await asyncio.wait_for(runner.connected.wait(), timeout=5)
                path = f"/mcp/cases/{staging_case.pk}/"
                return await post_with_token(path, token, promql_call("up"))
            finally:
                serving.cancel()

    response = async_to_sync(scenario)()

    assert response.status_code == 200
    assert response.json()["result"]["isError"] is False
    [call] = runner.calls
    assert call.arguments == {"query": "up"}
    [logged] = tool_calls_on_case(client, staging_user, staging_case)
    assert logged["actor"] == {"type": "agent_session", "id": str(session.pk)}
    assert logged["status"] == "completed"


def test_a_logged_in_user_still_needs_a_csrf_token(staging_user: User, staging_case: Case) -> None:
    async def scenario() -> object:
        async_client = AsyncClient(enforce_csrf_checks=True)
        await async_client.aforce_login(staging_user)
        path = f"/mcp/cases/{staging_case.pk}/"
        return await async_client.post(path, promql_call(), content_type="application/json")

    response = async_to_sync(scenario)()

    assert response.status_code == 403
