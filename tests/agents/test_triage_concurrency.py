"""The concurrency limit at the HTTP seam: at most 2 agent sessions run at once.

A triage that finds every slot taken waits: its alert stays `open`, and it starts when a
running session ends. To hold sessions open at the same time, a session's script runs the
queued jobs itself, the way a second worker would while the first session is still going.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from alert_reads import alert_as_operator
from alerts.alertmanager_payloads import open_alert
from django.contrib.auth.models import User
from django.test import Client
from pytest_django.fixtures import Settings
from scripted_agent import AgentContext, ScriptedAgentRuntime, gather_evidence_and_report

from ops_desk.alerts.models import AlertSource
from ops_desk.tenancy.models import Environment

pytestmark = pytest.mark.usefixtures("empty_job_queue")


def open_alerts(client: Client, token: str, count: int) -> list[int]:
    return [open_alert(client, token, host=f"web-{number}") for number in range(1, count + 1)]


def test_a_third_triage_waits_for_a_free_slot_then_runs(
    client: Client,
    staging_source_token: str,
    staging_user: User,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    first, second, third = open_alerts(client, staging_source_token, 3)
    third_alert_while_two_ran: list[dict[str, object]] = []

    def run_other_jobs_while_running(agent: AgentContext) -> dict[str, object]:
        if len(agent_runtime.sessions) < 2:
            run_jobs()  # The second session starts while this one runs.
        elif not third_alert_while_two_ran:
            run_jobs()  # The third triage finds both slots taken.
            third_alert_while_two_ran.append(alert_as_operator(Client(), staging_user, third))
        return gather_evidence_and_report(agent)

    agent_runtime.script = run_other_jobs_while_running

    run_jobs()

    [third_alert] = third_alert_while_two_ran
    assert third_alert["state"] == "open"
    assert third_alert["agent_sessions"] == []
    assert len(agent_runtime.requests) == 3
    for alert_id in (first, second, third):
        assert alert_as_operator(client, staging_user, alert_id)["state"] == "awaiting-human"


def test_the_limit_counts_sessions_in_every_environment(
    client: Client,
    staging_source_token: str,
    production: Environment,
    staging_user: User,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    """Issue #12: at most 2 agent sessions run at once in the whole deployment."""
    _source, production_token = AlertSource.issue(environment=production, name="prod am")
    open_alert(client, staging_source_token, host="web-1")
    open_alert(client, production_token, host="db-1")
    waiting = open_alert(client, staging_source_token, host="web-2")
    waiting_alert_while_two_ran: list[dict[str, object]] = []

    def run_other_jobs_while_running(agent: AgentContext) -> dict[str, object]:
        if len(agent_runtime.sessions) < 2:
            run_jobs()  # The production session starts while the first staging one runs.
        elif not waiting_alert_while_two_ran:
            run_jobs()  # The second staging triage finds both deployment slots taken.
            waiting_alert_while_two_ran.append(alert_as_operator(Client(), staging_user, waiting))
        return gather_evidence_and_report(agent)

    agent_runtime.script = run_other_jobs_while_running

    run_jobs()

    assert waiting_alert_while_two_ran[0]["state"] == "open"
    assert len(agent_runtime.requests) == 3


def test_the_limit_is_one_deployment_setting(
    client: Client,
    staging_source_token: str,
    staging_user: User,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
    settings: Settings,
) -> None:
    settings.MAX_CONCURRENT_AGENT_SESSIONS = 1
    first, second = open_alerts(client, staging_source_token, 2)
    second_alert_while_one_ran: list[dict[str, object]] = []

    def run_other_jobs_while_running(agent: AgentContext) -> dict[str, object]:
        if not second_alert_while_one_ran:
            run_jobs()
            second_alert_while_one_ran.append(alert_as_operator(Client(), staging_user, second))
        return gather_evidence_and_report(agent)

    agent_runtime.script = run_other_jobs_while_running

    run_jobs()

    assert second_alert_while_one_ran[0]["state"] == "open"
    assert len(agent_runtime.requests) == 2
    assert alert_as_operator(client, staging_user, second)["state"] == "awaiting-human"


def test_the_limit_is_not_an_environment_setting(client: Client, staging_user: User) -> None:
    """The cap counts every environment's sessions, so no one environment may set it."""
    client.force_login(staging_user)

    response = client.put(
        "/api/environments/staging/settings/max_concurrent_agent_sessions/",
        {"value": 1},
        content_type="application/json",
    )

    assert response.status_code == 404
