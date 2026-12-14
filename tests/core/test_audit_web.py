"""The web UI needs Django login and shows the audit log for the user's environments only."""

from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.test import Client

from ops_desk.audit.log import record
from ops_desk.tenancy.identity import UserIdentity
from ops_desk.tenancy.models import Environment


@pytest.mark.django_db
def test_audit_page_without_login_redirects_to_login(client: Client) -> None:
    response = client.get("/audit/")

    assert response.status_code == 302
    assert response["Location"].startswith("/accounts/login/")


def test_user_logs_in_with_username_and_password(client: Client, staging_user: User) -> None:
    response = client.post(
        "/accounts/login/", {"username": "stella", "password": "staging-pass"}, follow=True
    )

    assert response.status_code == 200
    assert response.context["user"] == staging_user


def test_staging_user_sees_staging_entries_and_nothing_from_production(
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
        payload={},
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

    response = client.get("/audit/")

    assert response.status_code == 200
    page = response.content.decode()
    assert "alert.comment" in page
    assert "alert.resolve" not in page
    assert "production" not in page
