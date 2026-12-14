"""Storm grouping at the HTTP seam: more than 5 alerts inside 2 minutes get one triage.

An alert is part of a storm when more than `storm_alert_threshold` alerts opened in its
environment in the `storm_window_seconds` up to and including its own opening. Its triage
covers every alert in the environment still waiting for triage.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta

import pytest
from alert_reads import alert_as_operator, items_of_kind
from alerts.alertmanager_payloads import alertmanager_alert, post_webhook, webhook_body
from django.contrib.auth.models import User
from django.test import Client
from fake_clock import FakeClock
from scripted_agent import DEFAULT_RESULT, ScriptedAgentRuntime

pytestmark = pytest.mark.usefixtures("empty_job_queue")


def open_alerts(client: Client, token: str, hosts: list[str]) -> list[int]:
    """Open one alert per host with a single webhook delivery. Return the alert IDs."""
    body = webhook_body(*[alertmanager_alert(host=host) for host in hosts])
    response = post_webhook(client, body, token)
    assert response.status_code == 200
    return response.json()["opened"]


def hosts(count: int, prefix: str = "web") -> list[str]:
    return [f"{prefix}-{number}" for number in range(1, count + 1)]


def test_six_alerts_inside_two_minutes_get_one_triage_that_covers_them_all(
    client: Client,
    clock: FakeClock,
    staging_source_token: str,
    staging_user: User,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    alert_ids = open_alerts(client, staging_source_token, hosts(3))
    clock.advance(timedelta(seconds=90))
    alert_ids += open_alerts(client, staging_source_token, hosts(3, prefix="db"))

    run_jobs()

    [request] = agent_runtime.requests
    for host in hosts(3) + hosts(3, prefix="db"):
        assert host in request.prompt
    session_ids = set()
    for alert_id in alert_ids:
        alert = alert_as_operator(client, staging_user, alert_id)
        assert alert["state"] == "awaiting-human"
        [result_item] = items_of_kind(alert, "triage_result")
        assert result_item["result"] == DEFAULT_RESULT
        session_ids |= {session["id"] for session in alert["agent_sessions"]}
    assert len(session_ids) == 1


def test_each_grouped_alert_points_at_the_lead_alert_for_its_tool_calls(
    client: Client,
    staging_source_token: str,
    staging_user: User,
    run_jobs: Callable[[], None],
) -> None:
    lead_id, *other_ids = open_alerts(client, staging_source_token, hosts(6))

    run_jobs()

    lead = alert_as_operator(client, staging_user, lead_id)
    assert items_of_kind(lead, "tool_call") != []
    for alert_id in other_ids:
        alert = alert_as_operator(client, staging_user, alert_id)
        assert items_of_kind(alert, "tool_call") == []
        [pointer] = items_of_kind(alert, "comment")
        assert f"alert #{lead_id}" in pointer["body"]
        assert f"/alerts/{lead_id}/" in pointer["body"]


def test_five_alerts_inside_two_minutes_are_triaged_one_by_one(
    client: Client,
    clock: FakeClock,
    staging_source_token: str,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    open_alerts(client, staging_source_token, hosts(5))

    run_jobs()

    assert len(agent_runtime.requests) == 5


def test_alerts_further_apart_than_the_window_are_not_a_storm(
    client: Client,
    clock: FakeClock,
    staging_source_token: str,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    open_alerts(client, staging_source_token, hosts(3))
    clock.advance(timedelta(seconds=121))
    open_alerts(client, staging_source_token, hosts(3, prefix="db"))

    run_jobs()

    assert len(agent_runtime.requests) == 6


def test_the_threshold_and_window_are_settings(
    client: Client,
    clock: FakeClock,
    staging_source_token: str,
    staging_user: User,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    client.force_login(staging_user)
    for key, value in (("storm_alert_threshold", 2), ("storm_window_seconds", 600)):
        client.put(
            f"/api/environments/staging/settings/{key}/",
            {"value": value},
            content_type="application/json",
        )
    open_alerts(client, staging_source_token, hosts(1))
    clock.advance(timedelta(minutes=5))
    open_alerts(client, staging_source_token, hosts(2, prefix="db"))

    run_jobs()

    assert len(agent_runtime.requests) == 1
