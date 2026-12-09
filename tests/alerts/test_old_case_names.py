"""Names from before the rename to alerts keep working: audit entries, paths, and pins.

> **Critical invariant:** never rewrite an existing audit entry. Entries with target type
> `case` and actions such as `case.transition` stay as they are, and every reader accepts
> them beside `alert` entries (ADR 0024).
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from alert_reads import alert_as_operator
from alertmanager_payloads import open_alert
from django.contrib.auth.models import User
from django.test import Client
from fake_clock import FakeClock

from ops_desk import clock as core_clock
from ops_desk.audit.models import AuditEntry
from ops_desk.tenancy.models import Environment

TRIAGE_RESULT = {
    "evidence": ["disk at 97%"],
    "findings": "logs filled the disk",
    "confidence": "high",
    "runbook_used": "",
    "recommendation": "Rotate the logs",
}


def write_case_entry(
    environment: Environment, alert_id: int, action: str, payload: dict[str, object]
) -> AuditEntry:
    """An audit entry as release 0.1.0 wrote it: target type `case`, action `case.*`."""
    return AuditEntry.objects.create(
        environment=environment,
        actor_type="agent_session",
        actor_id="1",
        action=action,
        target_type="case",
        target_id=str(alert_id),
        payload=payload,
        at=core_clock.now(),
    )


def test_the_timeline_shows_case_and_alert_entries_in_time_order(
    client: Client,
    staging: Environment,
    staging_source_token: str,
    staging_user: User,
    clock: FakeClock,
) -> None:
    alert_id = open_alert(client, staging_source_token)
    clock.advance(timedelta(minutes=1))
    write_case_entry(staging, alert_id, "case.transition", {"from": "open", "to": "triaging"})
    clock.advance(timedelta(minutes=1))
    write_case_entry(staging, alert_id, "case.triage_result", {"result": TRIAGE_RESULT})
    clock.advance(timedelta(minutes=1))
    write_case_entry(staging, alert_id, "case.transition", {"from": "triaging", "to": "open"})
    clock.advance(timedelta(minutes=1))
    client.force_login(staging_user)
    assert client.post(f"/api/alerts/{alert_id}/resolve/").status_code == 200

    timeline = alert_as_operator(client, staging_user, alert_id)["timeline"]

    assert [(item["kind"], item.get("to")) for item in timeline] == [
        ("state_change", "open"),
        ("state_change", "triaging"),
        ("triage_result", None),
        ("state_change", "open"),
        ("state_change", "resolved"),
    ]
    assert timeline[2]["result"] == TRIAGE_RESULT
    actions = AuditEntry.objects.filter(target_id=str(alert_id)).values_list("action", flat=True)
    assert set(actions) == {
        "alert.open",
        "alert.transition",
        "case.transition",
        "case.triage_result",
    }


def test_the_alert_page_shows_a_case_entry(
    client: Client, staging: Environment, staging_source_token: str, staging_user: User
) -> None:
    alert_id = open_alert(client, staging_source_token)
    write_case_entry(staging, alert_id, "case.triage_result", {"result": TRIAGE_RESULT})
    client.force_login(staging_user)

    page = client.get(f"/alerts/{alert_id}/").content.decode()

    assert "Rotate the logs" in page


def test_the_audit_page_lists_case_and_alert_entries(
    client: Client, staging: Environment, staging_source_token: str, staging_user: User
) -> None:
    alert_id = open_alert(client, staging_source_token)
    write_case_entry(staging, alert_id, "case.transition", {"from": "open", "to": "triaging"})
    client.force_login(staging_user)

    page = client.get("/audit/").content.decode()

    assert "case.transition" in page
    assert "alert.open" in page


@pytest.mark.parametrize(
    ("old_path", "new_path"),
    [
        ("/cases/", "/alerts/"),
        ("/cases/7/", "/alerts/7/"),
        ("/cases/7/comments/", "/alerts/7/comments/"),
        ("/cases/7/resolve/", "/alerts/7/resolve/"),
        ("/api/cases/", "/api/alerts/"),
        ("/api/cases/7/", "/api/alerts/7/"),
        ("/api/cases/7/resolve/", "/api/alerts/7/resolve/"),
        ("/mcp/cases/7/", "/mcp/alerts/7/"),
    ],
)
@pytest.mark.django_db
def test_an_old_path_redirects_permanently_to_the_new_one(
    client: Client, old_path: str, new_path: str
) -> None:
    response = client.get(old_path)

    assert response.status_code == 308
    assert response["Location"] == new_path


@pytest.mark.django_db
def test_a_post_to_an_old_api_path_redirects_with_308_and_keeps_the_query(
    client: Client,
) -> None:
    response = client.post("/api/cases/7/comments/?from=script", data={"body": "hi"})

    assert response.status_code == 308
    assert response["Location"] == "/api/alerts/7/comments/?from=script"
