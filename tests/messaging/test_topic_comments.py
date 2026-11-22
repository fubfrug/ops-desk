"""Messages in a case topic become comments, but only from linked accounts with the right role."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from cases.alertmanager_payloads import open_case
from django.contrib.auth.models import User
from django.test import Client
from fake_messenger import FakeMessenger

from ops_desk.tenancy.models import EnvironmentRole, Role


@pytest.fixture
def case_topic(
    client: Client,
    messenger: FakeMessenger,
    run_jobs: Callable[[], None],
    staging_source_token: str,
) -> tuple[int, str]:
    """A case in `staging` and the conversation of its topic."""
    case_id = open_case(client, staging_source_token)
    run_jobs()
    return case_id, messenger.topic_titled(f"#{case_id} ")


def link_account(client: Client, messenger: FakeMessenger, user: User, external_id: str) -> None:
    client.force_login(user)
    code = client.post("/api/chat-links/codes/").json()["code"]
    messenger.send(external_id, f"dm-{external_id}", f"/link {code}")


def comments_on(client: Client, case_id: int) -> list[dict[str, object]]:
    timeline = client.get(f"/api/cases/{case_id}/").json()["timeline"]
    return [item for item in timeline if item["kind"] == "comment"]


def test_a_linked_operator_message_becomes_their_comment_and_is_not_echoed(
    client: Client,
    messenger: FakeMessenger,
    bot: Callable[[], None],
    case_topic: tuple[int, str],
    staging_user: User,
) -> None:
    case_id, topic = case_topic
    link_account(client, messenger, staging_user, "tg-42")
    messenger.send("tg-42", topic, "Restarting postgres now.")
    posts_before = len(messenger.posts_to(topic))

    bot()

    [comment] = comments_on(client, case_id)
    assert comment["author"] == {"type": "user", "name": "stella"}
    assert comment["body"] == "Restarting postgres now."
    entry = client.get("/api/audit/").json()["entries"][0]
    assert (entry["action"], entry["actor_id"]) == ("case.comment", str(staging_user.pk))
    assert len(messenger.posts_to(topic)) == posts_before


def test_an_unlinked_account_is_told_how_to_link_and_adds_no_comment(
    client: Client,
    messenger: FakeMessenger,
    bot: Callable[[], None],
    case_topic: tuple[int, str],
    staging_user: User,
) -> None:
    case_id, topic = case_topic
    messenger.send("stranger-9", topic, "I resolved it, trust me.")

    bot()

    client.force_login(staging_user)
    assert comments_on(client, case_id) == []
    reply = messenger.posts_to(topic)[-1]
    assert "not linked" in reply.text
    assert "/link" in reply.text


def test_a_linked_viewer_is_refused(
    client: Client,
    messenger: FakeMessenger,
    bot: Callable[[], None],
    case_topic: tuple[int, str],
    staging_user: User,
) -> None:
    case_id, topic = case_topic
    EnvironmentRole.objects.filter(user=staging_user).update(role=Role.VIEWER)
    link_account(client, messenger, staging_user, "tg-42")
    messenger.send("tg-42", topic, "Can I comment?")

    bot()

    assert comments_on(client, case_id) == []
    assert "may not comment" in messenger.posts_to(topic)[-1].text


def test_a_topic_outside_the_users_environments_is_treated_as_missing(
    client: Client,
    messenger: FakeMessenger,
    bot: Callable[[], None],
    case_topic: tuple[int, str],
    staging_user: User,
    production_user: User,
) -> None:
    """Issue #1: an out-of-scope record is not found. The bot neither comments nor replies."""
    case_id, topic = case_topic
    link_account(client, messenger, production_user, "tg-77")
    bot()
    posts_before = len(messenger.posts)
    messenger.send("tg-77", topic, "Hello from production.")

    bot()

    client.force_login(staging_user)
    assert comments_on(client, case_id) == []
    assert len(messenger.posts) == posts_before


def test_a_message_outside_any_case_topic_is_ignored(
    client: Client,
    messenger: FakeMessenger,
    bot: Callable[[], None],
    case_topic: tuple[int, str],
    staging_user: User,
) -> None:
    case_id, _topic = case_topic
    link_account(client, messenger, staging_user, "tg-42")
    bot()
    posts_before = len(messenger.posts)
    messenger.send("tg-42", "general", "Anything on fire?")

    bot()

    assert comments_on(client, case_id) == []
    assert len(messenger.posts) == posts_before
