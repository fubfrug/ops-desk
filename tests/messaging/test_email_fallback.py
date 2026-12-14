"""When the chat app cannot be reached, notifications go to email instead."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from alerts.alertmanager_payloads import open_alert
from django.core.mail import EmailMessage
from django.test import Client
from fake_messenger import FakeMessenger
from pytest_django.fixtures import Settings


@pytest.fixture
def fallback_email(settings: Settings) -> None:
    settings.FALLBACK_EMAIL_TO = ["operator@example.test"]
    settings.DEFAULT_FROM_EMAIL = "ops-desk@example.test"


def test_a_page_alert_is_emailed_when_telegram_is_unreachable(
    client: Client,
    messenger: FakeMessenger,
    run_jobs: Callable[[], None],
    staging_source_token: str,
    fallback_email: None,
    mailoutbox: list[EmailMessage],
) -> None:
    messenger.reachable = False

    alert_id = open_alert(client, staging_source_token, severity="page")
    run_jobs()

    [email] = mailoutbox
    assert email.to == ["operator@example.test"]
    assert email.from_email == "ops-desk@example.test"
    assert f"#{alert_id} [staging]" in email.subject
    assert "DiskFull on web-1" in email.body
    assert "Severity: page" in email.body


def test_a_ticket_alert_is_not_emailed_when_telegram_is_unreachable(
    client: Client,
    messenger: FakeMessenger,
    run_jobs: Callable[[], None],
    staging_source_token: str,
    fallback_email: None,
    mailoutbox: list[EmailMessage],
) -> None:
    messenger.reachable = False

    open_alert(client, staging_source_token, severity="ticket")
    run_jobs()

    assert mailoutbox == []


def test_nothing_is_emailed_while_telegram_is_reachable(
    client: Client,
    messenger: FakeMessenger,
    run_jobs: Callable[[], None],
    staging_source_token: str,
    fallback_email: None,
    mailoutbox: list[EmailMessage],
) -> None:
    open_alert(client, staging_source_token, severity="page")
    run_jobs()

    assert mailoutbox == []
    # The opening reached the topic. Triage, which runs on every new alert, posts after it.
    assert messenger.posts[0].text.startswith("Alert #")
