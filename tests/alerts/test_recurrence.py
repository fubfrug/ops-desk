"""Recurrence: a resolved alert reopens inside the autoclose window, and a later alert links back.

The window runs from the moment the alert was resolved. The default is 7 days.
"""

from __future__ import annotations

from datetime import timedelta

from alert_reads import alert_as_operator
from alertmanager_payloads import alertmanager_alert, open_alert, post_webhook, webhook_body
from django.contrib.auth.models import User
from django.test import Client
from fake_clock import FakeClock

from ops_desk.jobs import autoclose_resolved_alerts

LATER = "2026-11-28T10:00:00Z"


def resolve(client: Client, user: User, alert_id: int) -> None:
    client.force_login(user)
    assert client.post(f"/api/alerts/{alert_id}/resolve/").status_code == 200


def fire_again(client: Client, token: str) -> dict[str, list[int]]:
    response = post_webhook(client, webhook_body(alertmanager_alert(starts_at=LATER)), token)
    assert response.status_code == 200
    return response.json()


def test_firing_inside_the_window_reopens_the_resolved_alert(
    client: Client, staging_source_token: str, staging_user: User, clock: FakeClock
) -> None:
    alert_id = open_alert(client, staging_source_token)
    resolve(client, staging_user, alert_id)
    clock.advance(timedelta(days=7) - timedelta(seconds=1))

    outcome = fire_again(client, staging_source_token)

    assert outcome == {"opened": [], "updated": [alert_id]}
    alert = alert_as_operator(client, staging_user, alert_id)
    assert alert["state"] == "open"
    last = [item for item in alert["timeline"] if item["kind"] == "state_change"][-1]
    assert (last["from"], last["to"]) == ("resolved", "open")
    assert last["actor"]["type"] == "alert_source"


def run_autoclose(clock: FakeClock) -> None:
    """Run the periodic autoclose job in-process, as the worker would at the clock's time."""
    autoclose_resolved_alerts(timestamp=int(clock.now().timestamp()))


def test_autoclose_leaves_an_alert_resolved_until_the_window_ends(
    client: Client, staging_source_token: str, staging_user: User, clock: FakeClock
) -> None:
    alert_id = open_alert(client, staging_source_token)
    resolve(client, staging_user, alert_id)
    clock.advance(timedelta(days=7) - timedelta(seconds=1))

    run_autoclose(clock)

    assert alert_as_operator(client, staging_user, alert_id)["state"] == "resolved"


def test_autoclose_closes_the_alert_when_the_window_ends_as_the_system_timer(
    client: Client, staging_source_token: str, staging_user: User, clock: FakeClock
) -> None:
    alert_id = open_alert(client, staging_source_token)
    resolve(client, staging_user, alert_id)
    clock.advance(timedelta(days=7))

    run_autoclose(clock)

    alert = alert_as_operator(client, staging_user, alert_id)
    assert alert["state"] == "closed"
    last = [item for item in alert["timeline"] if item["kind"] == "state_change"][-1]
    assert (last["from"], last["to"]) == ("resolved", "closed")
    assert last["actor"] == {"type": "system_timer", "id": "autoclose"}
    assert last["at"] == "2026-11-29T12:00:00+00:00"


def test_firing_after_close_opens_a_new_alert_linked_to_the_closed_one(
    client: Client, staging_source_token: str, staging_user: User, clock: FakeClock
) -> None:
    old_id = open_alert(client, staging_source_token)
    resolve(client, staging_user, old_id)
    clock.advance(timedelta(days=7))
    run_autoclose(clock)

    outcome = fire_again(client, staging_source_token)

    [new_id] = outcome["opened"]
    assert new_id != old_id
    assert alert_as_operator(client, staging_user, new_id)["earlier_alert"] == old_id
    assert alert_as_operator(client, staging_user, old_id)["later_alerts"] == [new_id]
    assert alert_as_operator(client, staging_user, old_id)["state"] == "closed"


def test_new_alert_links_the_most_recent_closed_alert(
    client: Client, staging_source_token: str, staging_user: User, clock: FakeClock
) -> None:
    first_id = open_alert(client, staging_source_token)
    resolve(client, staging_user, first_id)
    clock.advance(timedelta(days=7))
    run_autoclose(clock)
    [second_id] = fire_again(client, staging_source_token)["opened"]
    resolve(client, staging_user, second_id)
    clock.advance(timedelta(days=7))
    run_autoclose(clock)

    later = webhook_body(alertmanager_alert(starts_at="2026-12-20T10:00:00Z"))
    [third_id] = post_webhook(client, later, staging_source_token).json()["opened"]

    assert alert_as_operator(client, staging_user, third_id)["earlier_alert"] == second_id
    assert alert_as_operator(client, staging_user, first_id)["later_alerts"] == [second_id]


def test_firing_after_the_window_before_autoclose_ran_closes_and_links(
    client: Client, staging_source_token: str, staging_user: User, clock: FakeClock
) -> None:
    old_id = open_alert(client, staging_source_token)
    resolve(client, staging_user, old_id)
    clock.advance(timedelta(days=7))

    [new_id] = fire_again(client, staging_source_token)["opened"]

    old = alert_as_operator(client, staging_user, old_id)
    assert old["state"] == "closed"
    last = [item for item in old["timeline"] if item["kind"] == "state_change"][-1]
    assert last["actor"] == {"type": "system_timer", "id": "autoclose"}
    assert alert_as_operator(client, staging_user, new_id)["earlier_alert"] == old_id


def test_alert_pages_link_the_earlier_and_the_later_alert(
    client: Client, staging_source_token: str, staging_user: User, clock: FakeClock
) -> None:
    old_id = open_alert(client, staging_source_token)
    resolve(client, staging_user, old_id)
    clock.advance(timedelta(days=7))
    run_autoclose(clock)
    [new_id] = fire_again(client, staging_source_token)["opened"]

    new_page = client.get(f"/alerts/{new_id}/").content.decode()
    old_page = client.get(f"/alerts/{old_id}/").content.decode()

    assert f'href="/alerts/{old_id}/"' in new_page
    assert f'href="/alerts/{new_id}/"' in old_page


def test_first_alert_for_a_fingerprint_links_nothing(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    alert_id = open_alert(client, staging_source_token)

    alert = alert_as_operator(client, staging_user, alert_id)

    assert (alert["earlier_alert"], alert["later_alerts"]) == (None, [])


def test_autoclose_window_follows_the_setting(
    client: Client, staging_source_token: str, staging_user: User, clock: FakeClock
) -> None:
    client.force_login(staging_user)
    response = client.put(
        "/api/environments/staging/settings/autoclose_window_days/",
        {"value": 2},
        content_type="application/json",
    )
    assert response.status_code == 200
    alert_id = open_alert(client, staging_source_token)
    resolve(client, staging_user, alert_id)
    clock.advance(timedelta(days=2))

    run_autoclose(clock)

    assert alert_as_operator(client, staging_user, alert_id)["state"] == "closed"


def test_autoclose_leaves_alerts_in_other_states_alone(
    client: Client, staging_source_token: str, staging_user: User, clock: FakeClock
) -> None:
    alert_id = open_alert(client, staging_source_token)
    clock.advance(timedelta(days=30))

    run_autoclose(clock)

    assert alert_as_operator(client, staging_user, alert_id)["state"] == "open"
