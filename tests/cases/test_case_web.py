"""The web UI shows a case list and a case page, for the user's environments only."""

from __future__ import annotations

import pytest
from alertmanager_payloads import open_case
from django.contrib.auth.models import User
from django.test import Client


@pytest.mark.django_db
def test_case_list_without_login_redirects_to_login(client: Client) -> None:
    response = client.get("/cases/")

    assert response.status_code == 302
    assert response["Location"].startswith("/accounts/login/")


def test_case_list_shows_own_cases_and_nothing_from_production(
    client: Client,
    staging_source_token: str,
    production_source_token: str,
    staging_user: User,
) -> None:
    open_case(client, staging_source_token, alert_name="DiskFull")
    open_case(client, production_source_token, alert_name="HighLoad")
    client.force_login(staging_user)

    response = client.get("/cases/")

    assert response.status_code == 200
    page = response.content.decode()
    assert "DiskFull on web-1" in page
    assert "HighLoad" not in page


def test_case_page_shows_the_case(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    case_id = open_case(client, staging_source_token, alert_name="DiskFull", severity="page")
    client.force_login(staging_user)

    response = client.get(f"/cases/{case_id}/")

    assert response.status_code == 200
    page = response.content.decode()
    assert "DiskFull on web-1" in page
    assert "page" in page
    assert "open" in page
    assert "postgres" in page


def test_production_case_page_is_not_found_for_staging_user(
    client: Client, production_source_token: str, staging_user: User
) -> None:
    case_id = open_case(client, production_source_token)
    client.force_login(staging_user)

    response = client.get(f"/cases/{case_id}/")

    assert response.status_code == 404
