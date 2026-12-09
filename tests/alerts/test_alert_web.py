"""The web UI shows an alert list and an alert page, for the user's environments only."""

from __future__ import annotations

import pytest
from alertmanager_payloads import open_alert
from django.contrib.auth.models import User
from django.test import Client


@pytest.mark.django_db
def test_alert_list_without_login_redirects_to_login(client: Client) -> None:
    response = client.get("/alerts/")

    assert response.status_code == 302
    assert response["Location"].startswith("/accounts/login/")


def test_alert_list_shows_own_alerts_and_nothing_from_production(
    client: Client,
    staging_source_token: str,
    production_source_token: str,
    staging_user: User,
) -> None:
    open_alert(client, staging_source_token, alert_name="DiskFull")
    open_alert(client, production_source_token, alert_name="HighLoad")
    client.force_login(staging_user)

    response = client.get("/alerts/")

    assert response.status_code == 200
    page = response.content.decode()
    assert "DiskFull on web-1" in page
    assert "HighLoad" not in page


def test_alert_page_shows_the_alert(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    alert_id = open_alert(client, staging_source_token, alert_name="DiskFull", severity="page")
    client.force_login(staging_user)

    response = client.get(f"/alerts/{alert_id}/")

    assert response.status_code == 200
    page = response.content.decode()
    assert "DiskFull on web-1" in page
    assert "page" in page
    assert "open" in page
    assert "postgres" in page


def test_production_alert_page_is_not_found_for_staging_user(
    client: Client, production_source_token: str, staging_user: User
) -> None:
    alert_id = open_alert(client, production_source_token)
    client.force_login(staging_user)

    response = client.get(f"/alerts/{alert_id}/")

    assert response.status_code == 404
