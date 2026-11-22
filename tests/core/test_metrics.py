"""The metrics endpoint exports core health, and only to a scraper that holds the token."""

from __future__ import annotations

import pytest
from django.test import Client
from metrics_scrape import METRICS_URL, scrape


@pytest.mark.django_db
def test_core_health_reads_as_up(client: Client, metrics_token: str) -> None:
    samples = scrape(client)

    assert samples["ops_desk_up"] == 1
    assert samples["ops_desk_database_up"] == 1


@pytest.mark.django_db
def test_a_scrape_without_the_token_is_refused(client: Client, metrics_token: str) -> None:
    response = client.get(METRICS_URL)

    assert response.status_code == 401
    assert "ops_desk_up" not in response.content.decode()


@pytest.mark.django_db
def test_a_scrape_with_a_wrong_token_is_refused(client: Client, metrics_token: str) -> None:
    response = client.get(METRICS_URL, headers={"Authorization": "Bearer not-the-token"})

    assert response.status_code == 401


@pytest.mark.django_db
def test_the_endpoint_is_off_without_a_configured_token(client: Client) -> None:
    response = client.get(METRICS_URL, headers={"Authorization": "Bearer "})

    assert response.status_code == 404
