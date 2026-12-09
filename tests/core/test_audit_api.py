"""The JSON API serves the audit log, scoped to the environments the user holds a role in."""

from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.test import Client

from ops_desk.audit.log import record
from ops_desk.tenancy.identity import UserIdentity
from ops_desk.tenancy.models import Environment


@pytest.mark.django_db
def test_audit_list_without_login_is_refused(client: Client) -> None:
    response = client.get("/api/audit/")

    assert response.status_code == 401


def test_staging_user_lists_staging_entries_and_nothing_from_production(
    client: Client,
    staging: Environment,
    production: Environment,
    staging_user: User,
    production_user: User,
) -> None:
    record(
        actor=UserIdentity(staging_user),
        environment=staging,
        action="alert.comment",
        target_type="alert",
        target_id="17",
        payload={"text": "checked disk"},
    )
    record(
        actor=UserIdentity(production_user),
        environment=production,
        action="alert.resolve",
        target_type="alert",
        target_id="18",
        payload={},
    )
    client.force_login(staging_user)

    response = client.get("/api/audit/")

    assert response.status_code == 200
    entries = response.json()["entries"]
    assert len(entries) == 1
    entry = entries[0]
    assert entry["environment"] == "staging"
    assert entry["actor_type"] == "user"
    assert entry["actor_id"] == str(staging_user.pk)
    assert entry["action"] == "alert.comment"
    assert entry["target"] == {"type": "alert", "id": "17"}
    assert entry["payload"] == {"text": "checked disk"}
    assert entry["at"]


def record_comment(actor: User, environment: Environment) -> int:
    entry = record(
        actor=UserIdentity(actor),
        environment=environment,
        action="alert.comment",
        target_type="alert",
        target_id="1",
        payload={},
    )
    return entry.pk


def test_staging_user_reads_a_staging_entry(
    client: Client, staging: Environment, staging_user: User
) -> None:
    entry_id = record_comment(staging_user, staging)
    client.force_login(staging_user)

    response = client.get(f"/api/audit/{entry_id}/")

    assert response.status_code == 200
    assert response.json()["id"] == entry_id


def test_production_entry_is_not_found_for_staging_user(
    client: Client, production: Environment, production_user: User, staging_user: User
) -> None:
    entry_id = record_comment(production_user, production)
    client.force_login(staging_user)

    response = client.get(f"/api/audit/{entry_id}/")

    assert response.status_code == 404


def test_hidden_entry_and_missing_entry_answer_the_same(
    client: Client, production: Environment, production_user: User, staging_user: User
) -> None:
    entry_id = record_comment(production_user, production)
    client.force_login(staging_user)

    hidden = client.get(f"/api/audit/{entry_id}/")
    missing = client.get(f"/api/audit/{entry_id + 1000}/")

    assert (hidden.status_code, hidden.json()) == (missing.status_code, missing.json())


def test_filter_by_own_environment_lists_its_entries(
    client: Client, staging: Environment, staging_user: User
) -> None:
    record_comment(staging_user, staging)
    client.force_login(staging_user)

    response = client.get("/api/audit/?environment=staging")

    assert response.status_code == 200
    assert len(response.json()["entries"]) == 1


def test_filter_by_production_is_not_found_for_staging_user(
    client: Client, production: Environment, production_user: User, staging_user: User
) -> None:
    record_comment(production_user, production)
    client.force_login(staging_user)

    response = client.get("/api/audit/?environment=production")

    assert response.status_code == 404


def test_user_with_no_role_lists_nothing(
    client: Client, staging: Environment, staging_user: User
) -> None:
    record_comment(staging_user, staging)
    outsider = User.objects.create_user(username="olive", password="no-roles")
    client.force_login(outsider)

    response = client.get("/api/audit/")

    assert response.json() == {"entries": []}
