"""Read an alert the way an operator does, through the JSON API."""

from __future__ import annotations

from django.contrib.auth.models import User
from django.test import Client


def alert_as_operator(client: Client, user: User, alert_id: int) -> dict[str, object]:
    client.force_login(user)
    response = client.get(f"/api/alerts/{alert_id}/")
    assert response.status_code == 200, response.content
    return response.json()


def items_of_kind(alert: dict[str, object], kind: str) -> list[dict[str, object]]:
    return [item for item in alert["timeline"] if item["kind"] == kind]
