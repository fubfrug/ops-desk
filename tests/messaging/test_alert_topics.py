"""Each alert gets a topic, and its timeline reaches that topic."""

from __future__ import annotations

from collections.abc import Callable

from alerts.alertmanager_payloads import alertmanager_alert, open_alert, post_webhook, webhook_body
from asgiref.sync import async_to_sync
from django.contrib.auth.models import User
from django.test import Client
from fake_messenger import FakeMessenger

from ops_desk.alerts.models import Alert, AlertSource
from ops_desk.evidence.tool_runs import run_tool_on_alert
from ops_desk.settings_store.models import SettingValue
from ops_desk.tenancy.identity import UserIdentity
from ops_desk.tenancy.models import Environment


def test_a_new_page_alert_gets_a_topic_and_rings_the_operator(
    client: Client,
    messenger: FakeMessenger,
    run_jobs: Callable[[], None],
    staging_source_token: str,
) -> None:
    alert_id = open_alert(client, staging_source_token, severity="page")

    run_jobs()

    topic = messenger.topic_titled(f"#{alert_id} ")
    assert "DiskFull on web-1" in messenger.topics[topic]
    opening = messenger.posts_to(topic)[0]
    assert opening.notify is True
    assert "page" in opening.text
    assert "DiskFull on web-1" in opening.text


def test_each_environment_gets_its_topics_in_its_own_chat_group(
    client: Client,
    messenger: FakeMessenger,
    run_jobs: Callable[[], None],
    staging_source_token: str,
    production: Environment,
) -> None:
    SettingValue.objects.create(
        environment=production, key="telegram_chat_id", value="production-group"
    )
    _source, production_token = AlertSource.issue(environment=production, name="prod am")
    staging_alert = open_alert(client, staging_source_token)
    production_alert = open_alert(client, production_token, host="db-1")

    run_jobs()

    staging_topic = messenger.topic_titled(f"#{staging_alert} ")
    production_topic = messenger.topic_titled(f"#{production_alert} ")
    assert messenger.topic_groups[staging_topic] == "staging-group"
    assert messenger.topic_groups[production_topic] == "production-group"


def test_an_environment_without_a_chat_group_posts_nothing(
    client: Client,
    messenger: FakeMessenger,
    run_jobs: Callable[[], None],
    production: Environment,
) -> None:
    _source, production_token = AlertSource.issue(environment=production, name="prod am")
    open_alert(client, production_token)

    run_jobs()

    assert messenger.topics == {}


def test_a_ticket_alert_gets_a_topic_without_ringing_the_operator(
    client: Client,
    messenger: FakeMessenger,
    run_jobs: Callable[[], None],
    staging_source_token: str,
) -> None:
    alert_id = open_alert(client, staging_source_token, severity="ticket")

    run_jobs()

    opening = messenger.posts_to(messenger.topic_titled(f"#{alert_id} "))[0]
    assert opening.notify is False
    assert "ticket" in opening.text


def test_a_reopened_page_alert_rings_the_operator_again(
    client: Client,
    messenger: FakeMessenger,
    run_jobs: Callable[[], None],
    staging_source_token: str,
    staging_user: User,
) -> None:
    alert_id = open_alert(client, staging_source_token, severity="page")
    client.force_login(staging_user)
    client.post(f"/alerts/{alert_id}/resolve/")
    run_jobs()
    refire = webhook_body(alertmanager_alert(severity="page", starts_at="2026-11-22T11:00:00Z"))

    post_webhook(client, refire, staging_source_token)
    run_jobs()

    posts = messenger.posts_to(messenger.topic_titled(f"#{alert_id} "))
    [reopening] = [post for post in posts if post.text.startswith("State: resolved -> open")]
    assert reopening.notify is True
    [resolving] = [post for post in posts if post.text.startswith("State: open -> resolved")]
    assert resolving.notify is False


def test_a_reopened_ticket_alert_stays_silent(
    client: Client,
    messenger: FakeMessenger,
    run_jobs: Callable[[], None],
    staging_source_token: str,
    staging_user: User,
) -> None:
    alert_id = open_alert(client, staging_source_token, severity="ticket")
    client.force_login(staging_user)
    client.post(f"/alerts/{alert_id}/resolve/")
    run_jobs()
    refire = webhook_body(alertmanager_alert(severity="ticket", starts_at="2026-11-22T11:00:00Z"))

    post_webhook(client, refire, staging_source_token)
    run_jobs()

    posts = messenger.posts_to(messenger.topic_titled(f"#{alert_id} "))
    assert not any(post.notify for post in posts)


def test_a_web_comment_and_a_resolve_post_to_the_same_topic_in_order(
    client: Client,
    messenger: FakeMessenger,
    run_jobs: Callable[[], None],
    staging_source_token: str,
    staging_user: User,
) -> None:
    alert_id = open_alert(client, staging_source_token)
    client.force_login(staging_user)
    client.post(f"/alerts/{alert_id}/comments/", {"body": "Disk is at 99%, cleaning logs."})
    client.post(f"/alerts/{alert_id}/resolve/")

    run_jobs()

    assert len(messenger.topics) == 1
    posts = messenger.posts_to(messenger.topic_titled(f"#{alert_id} "))
    assert [post.text for post in posts[1:]] == [
        "stella: Disk is at 99%, cleaning logs.",
        "State: open -> resolved (stella)",
    ]
    assert not any(post.notify for post in posts[1:])


def test_a_repeat_firing_posts_to_the_existing_topic(
    client: Client,
    messenger: FakeMessenger,
    run_jobs: Callable[[], None],
    staging_source_token: str,
) -> None:
    alert_id = open_alert(client, staging_source_token)
    run_jobs()
    repeat = webhook_body(alertmanager_alert(starts_at="2026-11-22T11:00:00Z"))
    post_webhook(client, repeat, staging_source_token)

    run_jobs()

    assert len(messenger.topics) == 1
    posts = messenger.posts_to(messenger.topic_titled(f"#{alert_id} "))
    assert posts[-1].text.startswith("staging alertmanager: fired again (count 2)")


def test_a_tool_call_posts_one_short_line_without_its_output(
    client: Client,
    messenger: FakeMessenger,
    run_jobs: Callable[[], None],
    staging_source_token: str,
    staging_user: User,
) -> None:
    alert_id = open_alert(client, staging_source_token)
    alert = Alert.objects.get(pk=alert_id)
    async_to_sync(run_tool_on_alert)(UserIdentity(staging_user), alert, "promql", {"query": "up"})

    run_jobs()

    texts = [post.text for post in messenger.posts_to(messenger.topic_titled(f"#{alert_id} "))]
    assert "Tool promql: failed (stella)" in texts
    assert not any("no runner is connected" in text for text in texts)
