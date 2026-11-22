"""The core's HTTP surface answers a health request and names the running version."""

from __future__ import annotations

import pytest
from django.test import Client


@pytest.mark.django_db
def test_health_request_answers_ok(client: Client) -> None:
    response = client.get("/health/")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


@pytest.mark.django_db
def test_health_reports_the_version_baked_into_the_image(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPS_DESK_VERSION", "1.4.2")

    response = client.get("/health/")

    assert response.json() == {"status": "ok", "version": "1.4.2"}
