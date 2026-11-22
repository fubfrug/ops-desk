"""Dedup: repeat firings and recoveries land on the existing case, and retries count once."""

from __future__ import annotations

from alertmanager_payloads import alert, open_case, post_webhook, webhook_body
from django.contrib.auth.models import User
from django.test import Client

LATER = "2026-11-22T10:30:00Z"


def read_case(client: Client, user: User, case_id: int) -> dict[str, object]:
    client.force_login(user)
    response = client.get(f"/api/cases/{case_id}/")
    assert response.status_code == 200
    return response.json()


def case_ids(client: Client, user: User) -> list[int]:
    client.force_login(user)
    return [case["id"] for case in client.get("/api/cases/").json()["cases"]]


def comments(case: dict[str, object]) -> list[dict[str, object]]:
    return [item for item in case["timeline"] if item["kind"] == "comment"]


def test_repeat_firing_comments_on_the_open_case_and_opens_none(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    case_id = open_case(client, staging_source_token)

    response = post_webhook(client, webhook_body(alert(starts_at=LATER)), staging_source_token)

    assert response.status_code == 200
    assert response.json() == {"opened": [], "updated": [case_id]}
    assert case_ids(client, staging_user) == [case_id]
    [repeat] = comments(read_case(client, staging_user, case_id))
    assert "fired again" in repeat["body"]
    assert "count 2" in repeat["body"]
    assert "2026-11-22T10:30:00+00:00" in repeat["body"]
    assert repeat["author"] == {"type": "alert_source", "name": "staging alertmanager"}


def test_each_repeat_firing_raises_the_count(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    case_id = open_case(client, staging_source_token)
    for starts_at in ["2026-11-22T10:10:00Z", "2026-11-22T10:20:00Z"]:
        post_webhook(client, webhook_body(alert(starts_at=starts_at)), staging_source_token)

    bodies = [item["body"] for item in comments(read_case(client, staging_user, case_id))]

    assert ["count 2" in bodies[0], "count 3" in bodies[1]] == [True, True]


def test_webhook_retry_does_not_count_twice(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    case_id = open_case(client, staging_source_token)
    repeat = webhook_body(alert(starts_at=LATER))
    post_webhook(client, repeat, staging_source_token)

    retry = post_webhook(client, repeat, staging_source_token)

    assert retry.json() == {"opened": [], "updated": []}
    assert len(comments(read_case(client, staging_user, case_id))) == 1


def test_retry_of_the_first_firing_opens_no_second_case(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    case_id = open_case(client, staging_source_token)

    retry = post_webhook(client, webhook_body(alert()), staging_source_token)

    assert retry.json() == {"opened": [], "updated": []}
    assert case_ids(client, staging_user) == [case_id]
    assert comments(read_case(client, staging_user, case_id)) == []


def test_recovered_alert_comments_and_keeps_the_state(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    case_id = open_case(client, staging_source_token)

    response = post_webhook(client, webhook_body(alert(status="resolved")), staging_source_token)

    assert response.json() == {"opened": [], "updated": [case_id]}
    case = read_case(client, staging_user, case_id)
    assert case["state"] == "open"
    [recovered] = comments(case)
    assert recovered["body"].startswith("recovered")


def test_recovery_retry_comments_once(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    case_id = open_case(client, staging_source_token)
    recovery = webhook_body(alert(status="resolved"))

    post_webhook(client, recovery, staging_source_token)
    post_webhook(client, recovery, staging_source_token)

    assert len(comments(read_case(client, staging_user, case_id))) == 1


def test_recovery_with_no_case_does_nothing(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    response = post_webhook(client, webhook_body(alert(status="resolved")), staging_source_token)

    assert response.json() == {"opened": [], "updated": []}
    assert case_ids(client, staging_user) == []


def test_same_alert_in_another_environment_opens_its_own_case(
    client: Client,
    staging_source_token: str,
    production_source_token: str,
    staging_user: User,
    production_user: User,
) -> None:
    staging_case = open_case(client, staging_source_token)
    production_case = open_case(client, production_source_token)

    assert staging_case != production_case
    assert comments(read_case(client, staging_user, staging_case)) == []
    assert comments(read_case(client, production_user, production_case)) == []


def test_alert_without_fingerprint_or_start_time_is_refused(
    client: Client, staging_source_token: str
) -> None:
    for field in ["fingerprint", "startsAt"]:
        firing = alert()
        del firing[field]

        response = post_webhook(client, webhook_body(firing), staging_source_token)

        assert response.status_code == 400
