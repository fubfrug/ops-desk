"""The operator comments on and resolves an alert through the JSON API."""

from __future__ import annotations

import json

import pytest
from alertmanager_payloads import open_alert
from django.contrib.auth.models import User
from django.test import Client

from ops_desk.alerts.lifecycle import transition
from ops_desk.alerts.models import Alert, AlertState
from ops_desk.tenancy.identity import UserIdentity
from ops_desk.tenancy.models import EnvironmentRole, Role


def post_json(client: Client, url: str, body: object) -> object:
    return client.post(url, data=json.dumps(body), content_type="application/json")


def comment_url(alert_id: int) -> str:
    return f"/api/alerts/{alert_id}/comments/"


def resolve_url(alert_id: int) -> str:
    return f"/api/alerts/{alert_id}/resolve/"


def make_viewer(user: User) -> None:
    EnvironmentRole.objects.filter(user=user).update(role=Role.VIEWER)


def test_operator_comment_shows_on_the_timeline_and_is_audited(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    alert_id = open_alert(client, staging_source_token)
    client.force_login(staging_user)

    response = post_json(client, comment_url(alert_id), {"body": "Looking at it now."})

    assert response.status_code == 201
    timeline = client.get(f"/api/alerts/{alert_id}/").json()["timeline"]
    assert timeline[-1]["kind"] == "comment"
    assert timeline[-1]["body"] == "Looking at it now."
    assert timeline[-1]["author"] == {"type": "user", "name": "stella"}
    entry = client.get("/api/audit/").json()["entries"][0]
    assert (entry["action"], entry["actor_id"]) == ("alert.comment", str(staging_user.pk))


@pytest.mark.parametrize("body", [{"body": ""}, {"body": "   "}, {}, {"body": 7}, []])
def test_empty_or_malformed_comment_is_refused(
    client: Client, staging_source_token: str, staging_user: User, body: object
) -> None:
    alert_id = open_alert(client, staging_source_token)
    client.force_login(staging_user)

    response = post_json(client, comment_url(alert_id), body)

    assert response.status_code == 400


def test_operator_resolves_an_open_alert(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    alert_id = open_alert(client, staging_source_token)
    client.force_login(staging_user)

    response = client.post(resolve_url(alert_id))

    assert response.status_code == 200
    assert response.json()["state"] == "resolved"
    assert client.get(f"/api/alerts/{alert_id}/").json()["state"] == "resolved"


def test_resolving_an_alert_mid_triage_is_refused(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    alert_id = open_alert(client, staging_source_token)
    transition(Alert.objects.get(pk=alert_id), AlertState.TRIAGING, UserIdentity(staging_user))
    client.force_login(staging_user)

    response = client.post(resolve_url(alert_id))

    assert response.status_code == 409
    assert response.json()["state"] == "triaging"


def test_resolving_twice_is_refused(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    alert_id = open_alert(client, staging_source_token)
    client.force_login(staging_user)
    client.post(resolve_url(alert_id))

    response = client.post(resolve_url(alert_id))

    assert response.status_code == 409


def test_viewer_may_neither_comment_nor_resolve(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    alert_id = open_alert(client, staging_source_token)
    make_viewer(staging_user)
    client.force_login(staging_user)

    commented = post_json(client, comment_url(alert_id), {"body": "hello"})
    resolved = client.post(resolve_url(alert_id))

    assert (commented.status_code, resolved.status_code) == (403, 403)
    shown = client.get(f"/api/alerts/{alert_id}/").json()
    assert shown["state"] == "open"
    assert [item["kind"] for item in shown["timeline"]] == ["state_change"]


def test_other_environment_alert_is_not_found(
    client: Client, staging_source_token: str, production_user: User
) -> None:
    alert_id = open_alert(client, staging_source_token)
    client.force_login(production_user)

    commented = post_json(client, comment_url(alert_id), {"body": "hello"})
    resolved = client.post(resolve_url(alert_id))

    assert (commented.status_code, resolved.status_code) == (404, 404)


@pytest.mark.django_db
def test_actions_without_login_are_refused(client: Client) -> None:
    assert post_json(client, comment_url(1), {"body": "hello"}).status_code == 401
    assert client.post(resolve_url(1)).status_code == 401


def test_actions_refuse_get(client: Client, staging_source_token: str, staging_user: User) -> None:
    alert_id = open_alert(client, staging_source_token)
    client.force_login(staging_user)

    assert client.get(comment_url(alert_id)).status_code == 405
    assert client.get(resolve_url(alert_id)).status_code == 405
