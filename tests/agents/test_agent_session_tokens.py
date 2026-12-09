"""Agent session tokens at the HTTP seam: one per session, alert-bound, dead after the session.

The scripted agent uses its own token during the session; the test tries it again after.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from urllib.parse import urlsplit

import pytest
from alert_reads import alert_as_operator
from alerts.alertmanager_payloads import open_alert
from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.test import Client
from scripted_agent import AgentContext, ScriptedAgentRuntime, gather_evidence_and_report

from ops_desk.agents.models import AgentSession, ApproveScopeRefusedError
from ops_desk.alerts.models import Alert, AlertState
from ops_desk.audit.models import AuditEntry
from ops_desk.tenancy.models import Environment

# The in-process worker reads jobs on its own connection, so every test commits for real.
pytestmark = pytest.mark.usefixtures("empty_job_queue")

TOOLS_LIST = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}


def post_with_token(client: Client, path: str, token: str) -> int:
    response = client.post(
        path,
        data=json.dumps(TOOLS_LIST),
        content_type="application/json",
        headers={"Authorization": f"Bearer {token}"},
    )
    return response.status_code


def test_each_session_gets_its_own_token_that_dies_when_the_session_ends(
    client: Client,
    staging_source_token: str,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    open_alert(client, staging_source_token, alert_name="DiskFull")
    open_alert(client, staging_source_token, alert_name="HighLoad")

    run_jobs()

    first, second = agent_runtime.requests
    assert first.session_token != second.session_token
    for request in (first, second):
        path = urlsplit(request.mcp_url).path
        assert post_with_token(Client(), path, request.session_token) == 401


def test_the_token_works_during_the_session_and_only_for_its_own_alert(
    client: Client,
    staging: Environment,
    production: Environment,
    staging_source_token: str,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    # Both are past triage, so the hand-off after the session queues no triage for them.
    same_environment = Alert.objects.create(
        environment=staging, title="Other alert", state=AlertState.AWAITING_HUMAN
    )
    other_environment = Alert.objects.create(
        environment=production, title="Production alert", state=AlertState.AWAITING_HUMAN
    )
    statuses: dict[str, int] = {}

    def try_three_alerts(agent: AgentContext) -> dict[str, object]:
        token = agent.request.session_token
        statuses["own"] = agent.call("tools/list").status_code
        statuses["same"] = post_with_token(agent.client, mcp_path(same_environment), token)
        statuses["other"] = post_with_token(agent.client, mcp_path(other_environment), token)
        return gather_evidence_and_report(agent)

    agent_runtime.script = try_three_alerts
    open_alert(client, staging_source_token)

    run_jobs()

    assert statuses == {"own": 200, "same": 404, "other": 404}


def test_a_bad_token_is_refused_and_audited_without_the_token(
    client: Client, staging: Environment
) -> None:
    alert = Alert.objects.create(environment=staging, title="An alert")

    status = post_with_token(client, mcp_path(alert), "not-a-session-token")

    assert status == 401
    entry = AuditEntry.objects.get(action="agent_session.auth_refused")
    assert "not-a-session-token" not in json.dumps(entry.payload)


def test_a_session_token_is_not_a_login_for_the_json_api(
    client: Client,
    staging_source_token: str,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    statuses: list[int] = []

    def try_the_api(agent: AgentContext) -> dict[str, object]:
        api_path = agent.request.mcp_url.split("/mcp")[1]
        headers = {"Authorization": f"Bearer {agent.request.session_token}"}
        statuses.append(Client().get(f"/api{api_path}", headers=headers).status_code)
        statuses.append(Client().post(f"/api{api_path}resolve/", headers=headers).status_code)
        return gather_evidence_and_report(agent)

    agent_runtime.script = try_the_api
    open_alert(client, staging_source_token)

    run_jobs()

    assert statuses == [401, 401]


def test_a_triage_session_holds_no_approve_scope(
    client: Client,
    staging_source_token: str,
    staging_user: User,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    alert_id = open_alert(client, staging_source_token)

    run_jobs()

    [session] = alert_as_operator(client, staging_user, alert_id)["agent_sessions"]
    assert "approve" not in session["scopes"]
    entries = client.get("/api/audit/").json()["entries"]
    [start] = [entry for entry in entries if entry["action"] == "agent_session.start"]
    assert start["actor_type"] == "agent_session"
    assert "approve" not in start["payload"]["scopes"]


def test_no_agent_session_can_ever_be_given_approve_scope(staging: Environment) -> None:
    alert = Alert.objects.create(environment=staging, title="An alert")
    session, _token = AgentSession.start(
        alert=alert, scopes=("alert:read",), model="sonnet", expires_at=alert.opened_at
    )

    with pytest.raises(ApproveScopeRefusedError):
        AgentSession.start(
            alert=alert, scopes=("approve",), model="sonnet", expires_at=alert.opened_at
        )
    session.scopes = ["alert:read", "approve"]
    with pytest.raises(IntegrityError), transaction.atomic():
        session.save()


def mcp_path(alert: Alert) -> str:
    return f"/mcp/alerts/{alert.pk}/"
