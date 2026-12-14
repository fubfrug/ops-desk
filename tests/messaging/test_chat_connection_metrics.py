"""The metrics endpoint exports whether the core last reached the chat app."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from alerts.alertmanager_payloads import open_alert
from django.test import Client
from fake_clock import FakeClock
from fake_messenger import FakeMessenger
from metrics_scrape import scrape

from ops_desk.messaging.bot import poll_once
from ops_desk.messaging.seam import MessengerUnavailableError

CONNECTED = 'ops_desk_chat_connected{provider="fake"}'
LAST_CONNECTED = 'ops_desk_chat_last_connected_timestamp_seconds{provider="fake"}'


def test_a_failed_topic_post_reads_as_disconnected(
    client: Client,
    messenger: FakeMessenger,
    run_jobs: Callable[[], None],
    staging_source_token: str,
    metrics_token: str,
) -> None:
    messenger.reachable = False

    open_alert(client, staging_source_token)
    run_jobs()

    samples = scrape(client)
    assert samples[CONNECTED] == 0
    assert LAST_CONNECTED not in samples


def test_a_failed_bot_poll_reads_as_disconnected(
    client: Client, messenger: FakeMessenger, metrics_token: str
) -> None:
    messenger.reachable = False

    with pytest.raises(MessengerUnavailableError):
        poll_once(messenger)

    assert scrape(client)[CONNECTED] == 0


def test_a_successful_poll_after_an_outage_reads_as_connected(
    client: Client, messenger: FakeMessenger, metrics_token: str, clock: FakeClock
) -> None:
    messenger.reachable = False
    with pytest.raises(MessengerUnavailableError):
        poll_once(messenger)
    messenger.reachable = True

    poll_once(messenger)

    samples = scrape(client)
    assert samples[CONNECTED] == 1
    # The fake clock reads 2026-11-22 12:00 UTC.
    assert samples[LAST_CONNECTED] == 1795348800


@pytest.mark.django_db
def test_a_chat_app_never_checked_exports_no_connection_state(
    client: Client, metrics_token: str
) -> None:
    samples = scrape(client)

    assert not any(series.startswith("ops_desk_chat_connected") for series in samples)
