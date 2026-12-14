"""The alert API reads alerts through the scoping layer: other environments' alerts do not exist."""

from __future__ import annotations

import pytest
from alertmanager_payloads import open_alert
from django.contrib.auth.models import User
from django.test import Client


@pytest.mark.django_db
def test_alert_list_without_login_is_refused(client: Client) -> None:
    response = client.get("/api/alerts/")

    assert response.status_code == 401


def test_staging_user_reads_a_staging_alert(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    alert_id = open_alert(client, staging_source_token)
    client.force_login(staging_user)

    response = client.get(f"/api/alerts/{alert_id}/")

    assert response.status_code == 200
    assert response.json()["id"] == alert_id
    assert response.json()["environment"] == "staging"


def test_staging_alert_is_invisible_to_production_user(
    client: Client, staging_source_token: str, production_user: User
) -> None:
    alert_id = open_alert(client, staging_source_token)
    client.force_login(production_user)

    listed = client.get("/api/alerts/")
    read = client.get(f"/api/alerts/{alert_id}/")

    assert listed.json()["alerts"] == []
    assert read.status_code == 404


def test_hidden_alert_and_missing_alert_answer_the_same(
    client: Client, staging_source_token: str, production_user: User
) -> None:
    alert_id = open_alert(client, staging_source_token)
    client.force_login(production_user)

    hidden = client.get(f"/api/alerts/{alert_id}/")
    missing = client.get(f"/api/alerts/{alert_id + 1000}/")

    assert (hidden.status_code, hidden.json()) == (missing.status_code, missing.json())


def test_each_source_opens_alerts_only_in_its_own_environment(
    client: Client,
    staging_source_token: str,
    production_source_token: str,
    staging_user: User,
    production_user: User,
) -> None:
    staging_alert = open_alert(client, staging_source_token)
    production_alert = open_alert(client, production_source_token)

    client.force_login(staging_user)
    staging_ids = [alert["id"] for alert in client.get("/api/alerts/").json()["alerts"]]
    client.force_login(production_user)
    production_ids = [alert["id"] for alert in client.get("/api/alerts/").json()["alerts"]]

    assert staging_ids == [staging_alert]
    assert production_ids == [production_alert]
