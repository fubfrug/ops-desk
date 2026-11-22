"""Agent triage at the HTTP seam: an alert opens a case, a scripted agent triages it.

Each test posts to the Alertmanager webhook, runs the queued jobs in-process, and reads the
result through the JSON API and the case page, as an operator would.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from cases.alertmanager_payloads import open_case
from django.contrib.auth.models import User
from django.test import Client
from scripted_agent import DEFAULT_RESULT, ScriptedAgentRuntime

# The in-process worker reads jobs on its own connection, so every test commits for real.
pytestmark = pytest.mark.usefixtures("empty_job_queue")


def case_as_operator(client: Client, user: User, case_id: int) -> dict[str, object]:
    client.force_login(user)
    return client.get(f"/api/cases/{case_id}/").json()


def items_of_kind(case: dict[str, object], kind: str) -> list[dict[str, object]]:
    return [item for item in case["timeline"] if item["kind"] == kind]


def test_alert_is_triaged_and_the_result_is_on_the_case(
    client: Client,
    staging_source_token: str,
    staging_user: User,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    case_id = open_case(client, staging_source_token)

    run_jobs()

    case = case_as_operator(client, staging_user, case_id)
    assert case["state"] == "awaiting-human"
    [result_item] = items_of_kind(case, "triage_result")
    assert result_item["result"] == DEFAULT_RESULT
    assert result_item["actor"]["type"] == "agent_session"
    page = client.get(f"/cases/{case_id}/").content.decode()
    assert "Rotate the logs on web-1" in page
