"""Dedup: repeat firings and recoveries land on the existing alert, and retries count once."""

from __future__ import annotations

from alert_reads import alert_as_operator
from alertmanager_payloads import alertmanager_alert, open_alert, post_webhook, webhook_body
from django.contrib.auth.models import User
from django.test import Client

LATER = "2026-11-22T10:30:00Z"


def alert_ids(client: Client, user: User) -> list[int]:
    client.force_login(user)
    return [alert["id"] for alert in client.get("/api/alerts/").json()["alerts"]]


def comments(alert: dict[str, object]) -> list[dict[str, object]]:
    return [item for item in alert["timeline"] if item["kind"] == "comment"]


def test_repeat_firing_comments_on_the_open_alert_and_opens_none(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    alert_id = open_alert(client, staging_source_token)

    response = post_webhook(
        client, webhook_body(alertmanager_alert(starts_at=LATER)), staging_source_token
    )

    assert response.status_code == 200
    assert response.json() == {"opened": [], "updated": [alert_id]}
    assert alert_ids(client, staging_user) == [alert_id]
    [repeat] = comments(alert_as_operator(client, staging_user, alert_id))
    assert "fired again" in repeat["body"]
    assert "count 2" in repeat["body"]
    assert "2026-11-22T10:30:00+00:00" in repeat["body"]
    assert repeat["author"] == {"type": "alert_source", "name": "staging alertmanager"}


def test_each_repeat_firing_raises_the_count(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    alert_id = open_alert(client, staging_source_token)
    for starts_at in ["2026-11-22T10:10:00Z", "2026-11-22T10:20:00Z"]:
        post_webhook(
            client, webhook_body(alertmanager_alert(starts_at=starts_at)), staging_source_token
        )

    bodies = [item["body"] for item in comments(alert_as_operator(client, staging_user, alert_id))]

    assert ["count 2" in bodies[0], "count 3" in bodies[1]] == [True, True]


def test_webhook_retry_does_not_count_twice(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    alert_id = open_alert(client, staging_source_token)
    repeat = webhook_body(alertmanager_alert(starts_at=LATER))
    post_webhook(client, repeat, staging_source_token)

    retry = post_webhook(client, repeat, staging_source_token)

    assert retry.json() == {"opened": [], "updated": []}
    assert len(comments(alert_as_operator(client, staging_user, alert_id))) == 1


def test_retry_of_the_first_firing_opens_no_second_alert(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    alert_id = open_alert(client, staging_source_token)

    retry = post_webhook(client, webhook_body(alertmanager_alert()), staging_source_token)

    assert retry.json() == {"opened": [], "updated": []}
    assert alert_ids(client, staging_user) == [alert_id]
    assert comments(alert_as_operator(client, staging_user, alert_id)) == []


def test_recovered_alert_comments_and_keeps_the_state(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    alert_id = open_alert(client, staging_source_token)

    response = post_webhook(
        client, webhook_body(alertmanager_alert(status="resolved")), staging_source_token
    )

    assert response.json() == {"opened": [], "updated": [alert_id]}
    alert = alert_as_operator(client, staging_user, alert_id)
    assert alert["state"] == "open"
    [recovered] = comments(alert)
    assert recovered["body"].startswith("recovered")


def test_recovery_retry_comments_once(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    alert_id = open_alert(client, staging_source_token)
    recovery = webhook_body(alertmanager_alert(status="resolved"))

    post_webhook(client, recovery, staging_source_token)
    post_webhook(client, recovery, staging_source_token)

    assert len(comments(alert_as_operator(client, staging_user, alert_id))) == 1


def test_recovery_with_no_alert_does_nothing(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    response = post_webhook(
        client, webhook_body(alertmanager_alert(status="resolved")), staging_source_token
    )

    assert response.json() == {"opened": [], "updated": []}
    assert alert_ids(client, staging_user) == []


def test_same_alert_in_another_environment_opens_its_own_alert(
    client: Client,
    staging_source_token: str,
    production_source_token: str,
    staging_user: User,
    production_user: User,
) -> None:
    staging_alert = open_alert(client, staging_source_token)
    production_alert = open_alert(client, production_source_token)

    assert staging_alert != production_alert
    assert comments(alert_as_operator(client, staging_user, staging_alert)) == []
    assert comments(alert_as_operator(client, production_user, production_alert)) == []


def test_alert_without_fingerprint_or_start_time_is_refused(
    client: Client, staging_source_token: str
) -> None:
    for field in ["fingerprint", "startsAt"]:
        firing = alertmanager_alert()
        del firing[field]

        response = post_webhook(client, webhook_body(firing), staging_source_token)

        assert response.status_code == 400
