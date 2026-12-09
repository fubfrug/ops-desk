"""The triage sweep at the HTTP seam: lost sessions end, and waiting alerts get queued again.

A session is lost when its triage job died mid-session (the worker crashed or was killed).
Its alert would stay `triaging` and the session would hold a slot. The periodic sweep ends
such a session once it is well past `expires_at`, and hands its alert to a person.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta

import pytest
from alert_reads import alert_as_operator, items_of_kind
from alerts.alertmanager_payloads import open_alert
from django.contrib.auth.models import User
from django.test import Client
from fake_clock import FakeClock
from pytest_django.fixtures import Settings
from scripted_agent import AgentContext, ScriptedAgentRuntime, gather_evidence_and_report

from ops_desk import jobs

pytestmark = pytest.mark.usefixtures("empty_job_queue")


class WorkerCrashError(Exception):
    """Stands in for a worker that dies mid-session: nothing after it runs."""


def crash(agent: AgentContext) -> dict[str, object]:
    raise WorkerCrashError("the worker died")


def run_sweep(run_jobs: Callable[[], None]) -> None:
    jobs.sweep_triage.defer(timestamp=0)
    run_jobs()


def test_a_lost_session_ends_and_its_alert_goes_to_a_person(
    client: Client,
    clock: FakeClock,
    staging_source_token: str,
    staging_user: User,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    agent_runtime.script = crash
    alert_id = open_alert(client, staging_source_token)
    run_jobs()
    assert alert_as_operator(client, staging_user, alert_id)["state"] == "triaging"

    clock.advance(timedelta(minutes=30))  # Well past the 15-minute default time budget.
    run_sweep(run_jobs)

    alert = alert_as_operator(client, staging_user, alert_id)
    assert alert["state"] == "awaiting-human"
    [result_item] = items_of_kind(alert, "triage_result")
    assert "lost" in result_item["result"]["problem"]
    assert alert["agent_sessions"][0]["state"] == "failed"


def test_a_session_inside_its_budget_is_not_swept(
    client: Client,
    clock: FakeClock,
    staging_source_token: str,
    staging_user: User,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    agent_runtime.script = crash
    alert_id = open_alert(client, staging_source_token)
    run_jobs()

    clock.advance(timedelta(minutes=10))
    run_sweep(run_jobs)

    assert alert_as_operator(client, staging_user, alert_id)["state"] == "triaging"


def test_an_alert_that_waited_on_a_lost_session_is_triaged_after_the_sweep(
    client: Client,
    clock: FakeClock,
    staging_source_token: str,
    staging_user: User,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
    settings: Settings,
) -> None:
    settings.MAX_CONCURRENT_AGENT_SESSIONS = 1
    agent_runtime.script = crash
    open_alert(client, staging_source_token, host="web-1")
    run_jobs()
    agent_runtime.script = gather_evidence_and_report
    waiting_alert = open_alert(client, staging_source_token, host="web-2")
    run_jobs()
    assert alert_as_operator(client, staging_user, waiting_alert)["state"] == "open"

    clock.advance(timedelta(minutes=30))
    run_sweep(run_jobs)

    assert alert_as_operator(client, staging_user, waiting_alert)["state"] == "awaiting-human"
