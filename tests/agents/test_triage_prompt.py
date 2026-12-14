"""What the triage prompt holds: the alert, the alert history, earlier alerts, and the runbook.

The scripted agent runtime keeps every request the core sent it, so these tests read the
prompt from there, after driving the alert through the webhook and the API.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta

import pytest
from alert_reads import alert_as_operator, items_of_kind
from alerts.alertmanager_payloads import alertmanager_alert, open_alert, post_webhook, webhook_body
from django.contrib.auth.models import User
from django.test import Client
from fake_clock import FakeClock
from pytest_django.fixtures import Settings
from scripted_agent import ScriptedAgentRuntime

from ops_desk.alerts.models import Alert
from ops_desk.runbooks.models import RunbookDraft

RUNBOOK = "https://forgejo.example/ops/runbooks/disk-full.md"
DRAFT_URL = "https://git.example/floorwatch/infra/src/branch/ops-desk/runbook-disk-full-1/x.md"

# The in-process worker reads jobs on its own connection, so every test commits for real.
pytestmark = pytest.mark.usefixtures("empty_job_queue")


def test_the_prompt_holds_the_alert_its_history_and_the_runbook(
    client: Client,
    staging_source_token: str,
    staging_user: User,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    body = webhook_body(alertmanager_alert(host="db-7", service="mysql", runbook_url=RUNBOOK))
    alert_id = post_webhook(client, body, staging_source_token).json()["opened"][0]
    client.force_login(staging_user)
    client.post(f"/alerts/{alert_id}/comments/", {"body": "Backups run at 10:00."})

    run_jobs()

    [request] = agent_runtime.requests
    assert request.mcp_url.endswith(f"/mcp/alerts/{alert_id}/")
    assert request.model == "sonnet"
    for expected in ("DiskFull on db-7", "Host: db-7", "Service: mysql", "Severity: page"):
        assert expected in request.prompt
    assert f"Runbook: {RUNBOOK}" in request.prompt
    assert "comment by stella: Backups run at 10:00." in request.prompt
    assert '"runbook_used"' in request.prompt


def test_the_session_reaches_the_core_at_its_internal_url(
    settings: Settings,
    client: Client,
    staging_source_token: str,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    settings.CORE_INTERNAL_URL = "http://core:8000"
    alert_id = open_alert(client, staging_source_token)

    run_jobs()

    [request] = agent_runtime.requests
    assert request.mcp_url == f"http://core:8000/mcp/alerts/{alert_id}/"


def test_an_alert_without_a_runbook_says_so_in_the_prompt(
    client: Client,
    staging_source_token: str,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    open_alert(client, staging_source_token)

    run_jobs()

    [request] = agent_runtime.requests
    assert "Runbook: none (the alert has no `runbook_url` annotation)" in request.prompt
    assert "open_runbook_pr" in request.prompt


def test_the_prompt_asks_for_a_draft_when_the_runbook_link_is_dead(
    client: Client,
    staging_source_token: str,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    body = webhook_body(alertmanager_alert(runbook_url=RUNBOOK))
    post_webhook(client, body, staging_source_token)

    run_jobs()

    [request] = agent_runtime.requests
    assert "If you cannot read the runbook" in request.prompt


def test_a_later_alert_of_the_same_alert_is_told_about_the_open_draft(
    client: Client,
    staging_source_token: str,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    first_id = open_alert(client, staging_source_token)
    run_jobs()
    first = Alert.objects.get(pk=first_id)
    RunbookDraft.objects.create(
        environment=first.environment,
        alert=first,
        alert_name=first.alert_name,
        repository="floorwatch/infra",
        path="runbooks/disk-full.md",
        pr_number=42,
        pull_request_url="https://git.example/floorwatch/infra/pulls/42",
        branch="ops-desk/runbook-disk-full-1",
        base_branch="main",
        draft_url=DRAFT_URL,
        main_url="https://git.example/floorwatch/infra/src/branch/main/runbooks/disk-full.md",
    )
    body = webhook_body(alertmanager_alert(host="db-9"))

    post_webhook(client, body, staging_source_token)
    run_jobs()

    later_request = agent_runtime.requests[-1]
    assert f"Runbook: {DRAFT_URL} (draft, unreviewed)" in later_request.prompt


def test_a_linked_alert_prompt_includes_the_earlier_alert_and_its_triage(
    client: Client,
    staging_source_token: str,
    staging_user: User,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
    clock: FakeClock,
) -> None:
    first_id = open_alert(client, staging_source_token)
    run_jobs()
    client.force_login(staging_user)
    client.post(f"/api/alerts/{first_id}/resolve/")
    clock.advance(timedelta(days=8))  # Past the autoclose window: the next firing opens anew.

    later = webhook_body(alertmanager_alert(starts_at="2026-12-01T10:00:00Z"))
    second_id = post_webhook(client, later, staging_source_token).json()["opened"][0]
    run_jobs()

    _first_request, second_request = agent_runtime.requests
    assert second_request.mcp_url.endswith(f"/mcp/alerts/{second_id}/")
    assert f"Alert #{first_id}: DiskFull on web-1 (closed)" in second_request.prompt
    assert "Rotate the logs on web-1" in second_request.prompt


def test_a_reopened_alert_is_triaged_again_with_its_history(
    client: Client,
    staging_source_token: str,
    staging_user: User,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    alert_id = open_alert(client, staging_source_token)
    run_jobs()
    client.force_login(staging_user)
    client.post(f"/api/alerts/{alert_id}/resolve/")

    refire = webhook_body(alertmanager_alert(starts_at="2026-11-22T11:00:00Z"))
    post_webhook(client, refire, staging_source_token)
    run_jobs()

    _first_request, second_request = agent_runtime.requests
    assert "triage result:" in second_request.prompt
    assert "Rotate the logs on web-1" in second_request.prompt
    alert = alert_as_operator(client, staging_user, alert_id)
    assert alert["state"] == "awaiting-human"
    assert len(items_of_kind(alert, "triage_result")) == 2
