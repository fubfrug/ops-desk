"""Read a case the way an operator does, through the JSON API."""

from __future__ import annotations

from django.contrib.auth.models import User
from django.test import Client


def case_as_operator(client: Client, user: User, case_id: int) -> dict[str, object]:
    client.force_login(user)
    response = client.get(f"/api/cases/{case_id}/")
    assert response.status_code == 200, response.content
    return response.json()


def items_of_kind(case: dict[str, object], kind: str) -> list[dict[str, object]]:
    return [item for item in case["timeline"] if item["kind"] == kind]
