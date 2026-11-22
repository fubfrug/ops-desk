"""The core's HTTP surface answers a health request."""

from __future__ import annotations

import pytest
from django.test import Client


@pytest.mark.django_db
def test_health_request_answers_ok(client: Client) -> None:
    response = client.get("/health/")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
