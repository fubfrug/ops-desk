"""The JSON settings API: per-environment values, defaults, pins, audit, and scoping."""

from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.http import HttpResponse
from django.test import Client

from ops_desk.tenancy.models import Environment, EnvironmentRole, Role


def settings_by_key(response_json: dict[str, list[dict[str, object]]]) -> dict[str, dict]:
    return {setting["key"]: setting for setting in response_json["settings"]}


@pytest.mark.django_db
def test_settings_without_login_are_refused(client: Client) -> None:
    response = client.get("/api/environments/staging/settings/")

    assert response.status_code == 401


def test_unset_key_reads_as_its_default(
    client: Client, staging: Environment, staging_user: User
) -> None:
    client.force_login(staging_user)

    response = client.get("/api/environments/staging/settings/")

    assert response.status_code == 200
    autoclose = settings_by_key(response.json())["autoclose_window_days"]
    assert autoclose == {
        "key": "autoclose_window_days",
        "type": "int",
        "value": 7,
        "default": 7,
        "pinned": False,
        "pin_source": None,
    }


def put_value(client: Client, environment_slug: str, key: str, value: object) -> HttpResponse:
    return client.put(
        f"/api/environments/{environment_slug}/settings/{key}/",
        {"value": value},
        content_type="application/json",
    )


def test_written_value_reads_back_in_its_environment(
    client: Client, staging: Environment, staging_user: User
) -> None:
    client.force_login(staging_user)

    response = put_value(client, "staging", "autoclose_window_days", 3)

    assert response.status_code == 200
    assert response.json()["value"] == 3
    listed = settings_by_key(client.get("/api/environments/staging/settings/").json())
    assert listed["autoclose_window_days"]["value"] == 3
    assert listed["autoclose_window_days"]["default"] == 7


def test_value_in_one_environment_does_not_change_another(
    client: Client,
    staging: Environment,
    production: Environment,
    staging_user: User,
    production_user: User,
) -> None:
    client.force_login(staging_user)
    put_value(client, "staging", "triage_model", "haiku")
    client.force_login(production_user)

    response = client.get("/api/environments/production/settings/")

    assert settings_by_key(response.json())["triage_model"]["value"] == "sonnet"


def test_settings_change_writes_an_audit_entry_with_actor_and_time(
    client: Client, staging: Environment, staging_user: User
) -> None:
    client.force_login(staging_user)
    put_value(client, "staging", "autoclose_window_days", 3)
    put_value(client, "staging", "autoclose_window_days", 5)

    entries = client.get("/api/audit/?environment=staging").json()["entries"]

    assert len(entries) == 2
    newest = entries[0]
    assert newest["actor_type"] == "user"
    assert newest["actor_id"] == str(staging_user.pk)
    assert newest["action"] == "setting.change"
    assert newest["target"] == {"type": "setting", "id": "autoclose_window_days"}
    assert newest["payload"] == {"old": 3, "new": 5}
    assert newest["at"]


def test_write_for_another_environment_is_not_found(
    client: Client, staging: Environment, production: Environment, staging_user: User
) -> None:
    client.force_login(staging_user)

    response = put_value(client, "production", "autoclose_window_days", 3)

    assert response.status_code == 404
    assert response.json() == {"error": "not found"}


def test_read_for_another_environment_is_not_found(
    client: Client, staging: Environment, production: Environment, staging_user: User
) -> None:
    client.force_login(staging_user)

    response = client.get("/api/environments/production/settings/")

    assert response.status_code == 404


def test_write_to_unknown_key_is_not_found(
    client: Client, staging: Environment, staging_user: User
) -> None:
    client.force_login(staging_user)

    response = put_value(client, "staging", "no_such_setting", 3)

    assert response.status_code == 404


@pytest.mark.parametrize("bad_value", ["seven", True, 0, None, 2.5])
def test_write_with_wrong_type_or_range_is_refused(
    client: Client, staging: Environment, staging_user: User, bad_value: object
) -> None:
    client.force_login(staging_user)

    response = put_value(client, "staging", "autoclose_window_days", bad_value)

    assert response.status_code == 400
    listed = settings_by_key(client.get("/api/environments/staging/settings/").json())
    assert listed["autoclose_window_days"]["value"] == 7


def test_viewer_reads_settings_but_cannot_change_them(client: Client, staging: Environment) -> None:
    viewer = User.objects.create_user(username="vic", password="viewer-pass")
    EnvironmentRole.objects.create(user=viewer, environment=staging, role=Role.VIEWER)
    client.force_login(viewer)

    read = client.get("/api/environments/staging/settings/")
    write = put_value(client, "staging", "autoclose_window_days", 3)

    assert read.status_code == 200
    assert write.status_code == 403
    listed = settings_by_key(client.get("/api/environments/staging/settings/").json())
    assert listed["autoclose_window_days"]["value"] == 7


def test_write_with_malformed_body_is_refused(
    client: Client, staging: Environment, staging_user: User
) -> None:
    client.force_login(staging_user)

    response = client.put(
        "/api/environments/staging/settings/autoclose_window_days/",
        "not json",
        content_type="application/json",
    )

    assert response.status_code == 400
