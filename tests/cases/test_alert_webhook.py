"""The Alertmanager webhook: a valid token opens cases; a bad token or body is refused."""

from __future__ import annotations

import json

import pytest
from alertmanager_payloads import alert, post_webhook, webhook_body
from django.contrib.auth.models import User
from django.test import Client

from ops_desk.audit.models import AuditEntry
from ops_desk.settings_store.store import change_setting
from ops_desk.tenancy.identity import UserIdentity
from ops_desk.tenancy.models import Environment


def list_cases(client: Client, user: User) -> list[dict[str, object]]:
    client.force_login(user)
    response = client.get("/api/cases/")
    assert response.status_code == 200
    return response.json()["cases"]


def test_valid_alert_opens_a_case_in_the_source_environment(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    body = webhook_body(alert(alert_name="DiskFull", host="web-1", service="postgres"))

    response = post_webhook(client, body, staging_source_token)

    assert response.status_code == 200
    cases = list_cases(client, staging_user)
    assert len(cases) == 1
    case = cases[0]
    assert case["environment"] == "staging"
    assert case["state"] == "open"
    assert case["severity"] == "page"
    assert case["title"] == "DiskFull on web-1"
    assert case["alert"] == {"name": "DiskFull", "host": "web-1", "service": "postgres"}
    assert case["fingerprint"]


def test_host_and_service_labels_follow_the_environment_settings(
    client: Client, staging: Environment, staging_source_token: str, staging_user: User
) -> None:
    operator = UserIdentity(staging_user)
    change_setting(actor=operator, environment=staging, key="alert_host_label", raw_value="node")
    change_setting(actor=operator, environment=staging, key="alert_service_label", raw_value="app")
    firing = alert(alert_name="DiskFull")
    firing["labels"] = {"alertname": "DiskFull", "node": "db-3", "app": "billing"}

    post_webhook(client, webhook_body(firing), staging_source_token)

    case = list_cases(client, staging_user)[0]
    assert case["alert"] == {"name": "DiskFull", "host": "db-3", "service": "billing"}


@pytest.mark.parametrize("token", [None, "", "not-a-real-token"])
def test_missing_or_wrong_token_is_refused_and_audited(
    client: Client, staging_source_token: str, staging_user: User, token: str | None
) -> None:
    response = post_webhook(client, webhook_body(alert()), token)

    assert response.status_code == 401
    assert list_cases(client, staging_user) == []
    refusal = AuditEntry.objects.get()
    assert refusal.environment is None
    assert refusal.actor_type == "unauthenticated"
    assert refusal.actor_id == "127.0.0.1"
    assert refusal.action == "alert_source.auth_refused"
    assert "not-a-real-token" not in json.dumps(refusal.payload)


def test_token_is_read_only_from_the_bearer_scheme(
    client: Client, staging_source_token: str
) -> None:
    response = client.post(
        "/hooks/alertmanager/",
        data=json.dumps(webhook_body(alert())),
        content_type="application/json",
        headers={"Authorization": f"Basic {staging_source_token}"},
    )

    assert response.status_code == 401


def test_body_that_is_not_json_is_refused(client: Client, staging_source_token: str) -> None:
    response = client.post(
        "/hooks/alertmanager/",
        data=b"{not json",
        content_type="application/json",
        headers={"Authorization": f"Bearer {staging_source_token}"},
    )

    assert response.status_code == 400


@pytest.mark.parametrize(
    "body",
    [
        [],
        {"version": "4"},
        {"alerts": "DiskFull"},
        {"alerts": ["DiskFull"]},
        {"alerts": [{"status": "firing", "labels": {"host": "web-1"}}]},
        {"alerts": [{"status": "on fire", "labels": {"alertname": "DiskFull"}}]},
        {"alerts": [{"status": "firing", "labels": {"alertname": 7}}]},
    ],
)
def test_malformed_body_is_refused(client: Client, staging_source_token: str, body: object) -> None:
    response = post_webhook(client, body, staging_source_token)

    assert response.status_code == 400


def test_one_malformed_alert_stores_none_of_the_body(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    body = webhook_body(alert(), {"status": "firing", "labels": {}})

    response = post_webhook(client, body, staging_source_token)

    assert response.status_code == 400
    assert list_cases(client, staging_user) == []


def test_each_firing_alert_in_one_webhook_opens_its_own_case(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    body = webhook_body(
        alert(alert_name="DiskFull", host="web-1"),
        alert(alert_name="DiskFull", host="web-2"),
        alert(alert_name="HighLoad", host="web-1", severity="ticket"),
    )

    response = post_webhook(client, body, staging_source_token)

    assert response.status_code == 200
    titles = sorted(case["title"] for case in list_cases(client, staging_user))
    assert titles == ["DiskFull on web-1", "DiskFull on web-2", "HighLoad on web-1"]


def test_resolved_alert_opens_no_case(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    body = webhook_body(alert(status="resolved"))

    response = post_webhook(client, body, staging_source_token)

    assert response.status_code == 200
    assert list_cases(client, staging_user) == []


def test_fingerprint_is_alert_name_host_and_service(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    body = webhook_body(
        alert(alert_name="DiskFull", host="web-1", service="postgres", severity="page"),
        alert(alert_name="DiskFull", host="web-1", service="postgres", severity="ticket"),
        alert(alert_name="DiskFull", host="web-2", service="postgres"),
        alert(alert_name="DiskFull", host="web-1", service="nginx"),
        alert(alert_name="HighLoad", host="web-1", service="postgres"),
    )

    response = post_webhook(client, body, staging_source_token)

    fingerprints = [case["fingerprint"] for case in list_cases(client, staging_user)]
    assert len(fingerprints) == 4
    assert len(set(fingerprints)) == 4
    assert len(response.json()["updated"]) == 1


def test_alert_without_summary_is_titled_by_its_name(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    firing = alert(alert_name="DiskFull")
    firing["annotations"] = {}

    post_webhook(client, webhook_body(firing), staging_source_token)

    assert list_cases(client, staging_user)[0]["title"] == "DiskFull"


def test_case_opening_is_audited_with_the_alert_source_as_actor(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    post_webhook(client, webhook_body(alert()), staging_source_token)
    case_id = list_cases(client, staging_user)[0]["id"]

    entries = client.get("/api/audit/").json()["entries"]

    assert len(entries) == 1
    entry = entries[0]
    assert entry["environment"] == "staging"
    assert entry["actor_type"] == "alert_source"
    assert entry["actor_id"]
    assert entry["action"] == "case.open"
    assert entry["target"] == {"type": "case", "id": str(case_id)}
