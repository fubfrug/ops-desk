"""What the triage prompt holds: the alert, the case history, earlier cases, and the runbook.

The scripted agent runtime keeps every request the core sent it, so these tests read the
prompt from there, after driving the case through the webhook and the API.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta

import pytest
from case_reads import case_as_operator, items_of_kind
from cases.alertmanager_payloads import alert, open_case, post_webhook, webhook_body
from django.contrib.auth.models import User
from django.test import Client
from fake_clock import FakeClock
from scripted_agent import ScriptedAgentRuntime

RUNBOOK = "https://forgejo.example/ops/runbooks/disk-full.md"

# The in-process worker reads jobs on its own connection, so every test commits for real.
pytestmark = pytest.mark.usefixtures("empty_job_queue")


def test_the_prompt_holds_the_alert_its_history_and_the_runbook(
    client: Client,
    staging_source_token: str,
    staging_user: User,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    body = webhook_body(alert(host="db-7", service="mysql", runbook_url=RUNBOOK))
    case_id = post_webhook(client, body, staging_source_token).json()["opened"][0]
    client.force_login(staging_user)
    client.post(f"/cases/{case_id}/comments/", {"body": "Backups run at 10:00."})

    run_jobs()

    [request] = agent_runtime.requests
    assert request.mcp_url.endswith(f"/mcp/cases/{case_id}/")
    assert request.model == "sonnet"
    for expected in ("DiskFull on db-7", "Host: db-7", "Service: mysql", "Severity: page"):
        assert expected in request.prompt
    assert f"Runbook: {RUNBOOK}" in request.prompt
    assert "comment by stella: Backups run at 10:00." in request.prompt
    assert '"runbook_used"' in request.prompt


def test_a_case_without_a_runbook_says_so_in_the_prompt(
    client: Client,
    staging_source_token: str,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    open_case(client, staging_source_token)

    run_jobs()

    [request] = agent_runtime.requests
    assert "Runbook: none (the alert has no `runbook_url` annotation)" in request.prompt


def test_a_linked_case_prompt_includes_the_earlier_case_and_its_triage(
    client: Client,
    staging_source_token: str,
    staging_user: User,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
    clock: FakeClock,
) -> None:
    first_id = open_case(client, staging_source_token)
    run_jobs()
    client.force_login(staging_user)
    client.post(f"/api/cases/{first_id}/resolve/")
    clock.advance(timedelta(days=8))  # Past the autoclose window: the next firing opens anew.

    later = webhook_body(alert(starts_at="2026-12-01T10:00:00Z"))
    second_id = post_webhook(client, later, staging_source_token).json()["opened"][0]
    run_jobs()

    _first_request, second_request = agent_runtime.requests
    assert second_request.mcp_url.endswith(f"/mcp/cases/{second_id}/")
    assert f"Case #{first_id}: DiskFull on web-1 (closed)" in second_request.prompt
    assert "Rotate the logs on web-1" in second_request.prompt


def test_a_reopened_case_is_triaged_again_with_its_history(
    client: Client,
    staging_source_token: str,
    staging_user: User,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    case_id = open_case(client, staging_source_token)
    run_jobs()
    client.force_login(staging_user)
    client.post(f"/api/cases/{case_id}/resolve/")

    refire = webhook_body(alert(starts_at="2026-11-22T11:00:00Z"))
    post_webhook(client, refire, staging_source_token)
    run_jobs()

    _first_request, second_request = agent_runtime.requests
    assert "triage result:" in second_request.prompt
    assert "Rotate the logs on web-1" in second_request.prompt
    case = case_as_operator(client, staging_user, case_id)
    assert case["state"] == "awaiting-human"
    assert len(items_of_kind(case, "triage_result")) == 2
