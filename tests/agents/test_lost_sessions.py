"""The triage sweep at the HTTP seam: lost sessions end, and waiting cases get queued again.

A session is lost when its triage job died mid-session (the worker crashed or was killed).
Its case would stay `triaging` and the session would hold a slot. The periodic sweep ends
such a session once it is well past `expires_at`, and hands its case to a person.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta

import pytest
from case_reads import case_as_operator, items_of_kind
from cases.alertmanager_payloads import open_case
from django.contrib.auth.models import User
from django.test import Client
from fake_clock import FakeClock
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


def test_a_lost_session_ends_and_its_case_goes_to_a_person(
    client: Client,
    clock: FakeClock,
    staging_source_token: str,
    staging_user: User,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    agent_runtime.script = crash
    case_id = open_case(client, staging_source_token)
    run_jobs()
    assert case_as_operator(client, staging_user, case_id)["state"] == "triaging"

    clock.advance(timedelta(minutes=30))  # Well past the 15-minute default time budget.
    run_sweep(run_jobs)

    case = case_as_operator(client, staging_user, case_id)
    assert case["state"] == "awaiting-human"
    [result_item] = items_of_kind(case, "triage_result")
    assert "lost" in result_item["result"]["problem"]
    assert case["agent_sessions"][0]["state"] == "failed"


def test_a_session_inside_its_budget_is_not_swept(
    client: Client,
    clock: FakeClock,
    staging_source_token: str,
    staging_user: User,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    agent_runtime.script = crash
    case_id = open_case(client, staging_source_token)
    run_jobs()

    clock.advance(timedelta(minutes=10))
    run_sweep(run_jobs)

    assert case_as_operator(client, staging_user, case_id)["state"] == "triaging"


def test_a_case_that_waited_on_a_lost_session_is_triaged_after_the_sweep(
    client: Client,
    clock: FakeClock,
    staging_source_token: str,
    staging_user: User,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    client.force_login(staging_user)
    client.put(
        "/api/environments/staging/settings/max_concurrent_agent_sessions/",
        {"value": 1},
        content_type="application/json",
    )
    agent_runtime.script = crash
    open_case(client, staging_source_token, host="web-1")
    run_jobs()
    agent_runtime.script = gather_evidence_and_report
    waiting_case = open_case(client, staging_source_token, host="web-2")
    run_jobs()
    assert case_as_operator(client, staging_user, waiting_case)["state"] == "open"

    clock.advance(timedelta(minutes=30))
    run_sweep(run_jobs)

    assert case_as_operator(client, staging_user, waiting_case)["state"] == "awaiting-human"
