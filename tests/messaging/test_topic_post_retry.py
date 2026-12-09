"""A topic post that cannot reach the chat app is retried, and later posts wait their turn.

Issue #14 and story 74: the timeline reaches the topic, and both views stay in sync. The
fallback email goes out once, on the first failure, not on every retry.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from alerts.alertmanager_payloads import open_alert
from django.contrib.auth.models import User
from django.core.mail import EmailMessage
from django.db import connection
from django.test import Client
from fake_messenger import FakeMessenger
from pytest_django.fixtures import Settings


def make_retries_due() -> None:
    """Move every waiting job's retry time to now, as if the backoff had passed."""
    with connection.cursor() as cursor:
        cursor.execute("UPDATE procrastinate_jobs SET scheduled_at = now() WHERE status = 'todo'")


@pytest.fixture
def fallback_email(settings: Settings) -> None:
    settings.FALLBACK_EMAIL_TO = ["operator@example.test"]


def test_a_failed_topic_post_is_retried_and_later_posts_keep_their_order(
    client: Client,
    messenger: FakeMessenger,
    run_jobs: Callable[[], None],
    staging_source_token: str,
    staging_user: User,
    fallback_email: None,
    mailoutbox: list[EmailMessage],
) -> None:
    messenger.reachable = False
    alert_id = open_alert(client, staging_source_token, severity="page")
    run_jobs()
    messenger.reachable = True
    client.force_login(staging_user)
    client.post(f"/alerts/{alert_id}/comments/", {"body": "Looking now."})

    run_jobs()
    assert messenger.posts == []

    make_retries_due()
    run_jobs()

    posts = messenger.posts_to(messenger.topic_titled(f"#{alert_id} "))
    assert posts[0].text.startswith(f"Alert #{alert_id} opened")
    assert "stella: Looking now." in [post.text for post in posts]
    assert len(mailoutbox) == 1
