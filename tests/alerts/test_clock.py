"""The core reads the current time from one injectable clock, so tests control it."""

from __future__ import annotations

from datetime import timedelta

from alertmanager_payloads import open_alert
from django.contrib.auth.models import User
from django.test import Client
from fake_clock import FakeClock


def test_alert_open_time_comes_from_the_clock(
    client: Client, staging_source_token: str, staging_user: User, clock: FakeClock
) -> None:
    clock.advance(timedelta(days=3))

    alert_id = open_alert(client, staging_source_token)

    client.force_login(staging_user)
    alert = client.get(f"/api/alerts/{alert_id}/").json()
    assert alert["opened_at"] == "2026-11-25T12:00:00+00:00"
    [opening] = alert["timeline"]
    assert opening["at"] == "2026-11-25T12:00:00+00:00"


def test_comment_time_comes_from_the_clock(
    client: Client, staging_source_token: str, staging_user: User, clock: FakeClock
) -> None:
    alert_id = open_alert(client, staging_source_token)
    client.force_login(staging_user)
    clock.advance(timedelta(minutes=5))

    response = client.post(
        f"/api/alerts/{alert_id}/comments/", {"body": "looking"}, content_type="application/json"
    )

    comment = response.json()["timeline"][-1]
    assert comment["at"] == "2026-11-22T12:05:00+00:00"
