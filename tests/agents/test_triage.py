"""Agent triage at the HTTP seam: an alert opens an alert, a scripted agent triages it.

Each test posts to the Alertmanager webhook, runs the queued jobs in-process, and reads the
result through the JSON API and the alert page, as an operator would.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from alert_reads import alert_as_operator, items_of_kind
from alerts.alertmanager_payloads import alertmanager_alert, open_alert, post_webhook, webhook_body
from django.contrib.auth.models import User
from django.test import Client
from scripted_agent import (
    DEFAULT_RESULT,
    AgentContext,
    ScriptedAgentRuntime,
    gather_evidence_and_report,
)

from ops_desk import jobs
from ops_desk.agents.runtime import AgentRuntimeError
from ops_desk.alerts.models import Alert

# The in-process worker reads jobs on its own connection, so every test commits for real.
pytestmark = pytest.mark.usefixtures("empty_job_queue")


def test_alert_is_triaged_and_the_result_is_on_the_alert(
    client: Client,
    staging_source_token: str,
    staging_user: User,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    alert_id = open_alert(client, staging_source_token)

    run_jobs()

    alert = alert_as_operator(client, staging_user, alert_id)
    assert alert["state"] == "awaiting-human"
    [result_item] = items_of_kind(alert, "triage_result")
    assert result_item["result"] == DEFAULT_RESULT
    assert result_item["actor"]["type"] == "agent_session"
    page = client.get(f"/alerts/{alert_id}/").content.decode()
    assert "Rotate the logs on web-1" in page


def test_the_alert_is_triaging_while_the_session_runs_and_its_tool_calls_are_logged(
    client: Client,
    staging_source_token: str,
    staging_user: User,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    seen_states: list[str] = []

    def look_at_the_alert_then_query(agent: AgentContext) -> dict[str, object]:
        operator = Client()
        operator.force_login(staging_user)
        alert_path = agent.request.mcp_url.split("/mcp")[1]
        seen_states.append(operator.get(f"/api{alert_path}").json()["state"])
        return gather_evidence_and_report(agent)

    agent_runtime.script = look_at_the_alert_then_query
    alert_id = open_alert(client, staging_source_token)

    run_jobs()

    assert seen_states == ["triaging"]
    alert = alert_as_operator(client, staging_user, alert_id)
    [tool_call] = items_of_kind(alert, "tool_call")
    [session] = alert["agent_sessions"]
    assert tool_call["tool"] == "promql"
    assert tool_call["actor"] == {"type": "agent_session", "id": str(session["id"])}
    states = [(item["from"], item["to"]) for item in items_of_kind(alert, "state_change")]
    assert states == [(None, "open"), ("open", "triaging"), ("triaging", "awaiting-human")]


def test_the_transcript_is_stored_on_the_alert(
    client: Client,
    staging_source_token: str,
    staging_user: User,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    alert_id = open_alert(client, staging_source_token)

    run_jobs()

    [session] = alert_as_operator(client, staging_user, alert_id)["agent_sessions"]
    assert session["state"] == "finished"
    assert session["model"] == "sonnet"
    assert "Rotate the logs on web-1" in session["transcript"]
    assert "Transcript" in client.get(f"/alerts/{alert_id}/").content.decode()


def test_a_repeat_firing_on_a_triaged_alert_starts_no_new_triage(
    client: Client,
    staging_source_token: str,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    open_alert(client, staging_source_token)
    run_jobs()

    repeat = webhook_body(alertmanager_alert(starts_at="2026-11-22T11:00:00Z"))
    post_webhook(client, repeat, staging_source_token)
    run_jobs()

    assert len(agent_runtime.requests) == 1


def test_one_triage_per_alert_even_when_the_job_is_queued_twice(
    client: Client,
    staging_source_token: str,
    staging_user: User,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    alert_id = open_alert(client, staging_source_token)
    jobs.queue_triage(Alert.objects.get(pk=alert_id))  # As a retried job would be.

    run_jobs()

    assert len(agent_runtime.requests) == 1
    alert = alert_as_operator(client, staging_user, alert_id)
    assert len(alert["agent_sessions"]) == 1
    assert len(items_of_kind(alert, "triage_result")) == 1


def test_a_session_that_cannot_run_still_hands_the_alert_to_a_person(
    client: Client,
    staging_source_token: str,
    staging_user: User,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    def fail_to_start(agent: AgentContext) -> dict[str, object]:
        raise AgentRuntimeError("could not start '/nonexistent/claude'")

    agent_runtime.script = fail_to_start
    alert_id = open_alert(client, staging_source_token)

    run_jobs()

    alert = alert_as_operator(client, staging_user, alert_id)
    assert alert["state"] == "awaiting-human"
    [result_item] = items_of_kind(alert, "triage_result")
    assert "could not start" in result_item["result"]["problem"]
    assert alert["agent_sessions"][0]["state"] == "failed"


def test_a_session_without_a_structured_result_says_so_on_the_alert(
    client: Client,
    staging_source_token: str,
    staging_user: User,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    agent_runtime.script = lambda agent: None
    alert_id = open_alert(client, staging_source_token)

    run_jobs()

    alert = alert_as_operator(client, staging_user, alert_id)
    [result_item] = items_of_kind(alert, "triage_result")
    assert result_item["result"]["problem"] == "the agent gave no structured result"
    page = client.get(f"/alerts/{alert_id}/").content.decode()
    assert "the agent gave no structured result" in page
