"""A topic post queued for a `case.*` audit entry before the upgrade still posts.

> **Critical invariant:** never rewrite an existing audit entry. Release 0.1.0 wrote entries
> with target type `case`, and the Telegram poster reads them beside `alert` entries.
"""

from __future__ import annotations

from collections.abc import Callable

from alertmanager_payloads import open_alert
from django.test import Client
from fake_messenger import FakeMessenger

from ops_desk import jobs
from ops_desk.audit.models import AuditEntry
from ops_desk.tenancy.models import Environment


def test_a_queued_post_of_a_case_entry_reaches_the_alert_topic(
    client: Client,
    staging: Environment,
    messenger: FakeMessenger,
    run_jobs: Callable[[], None],
    staging_source_token: str,
) -> None:
    alert_id = open_alert(client, staging_source_token, severity="page")
    run_jobs()
    entry = AuditEntry.objects.create(
        environment=staging,
        actor_type="alert_source",
        actor_id="1",
        action="case.transition",
        target_type="case",
        target_id=str(alert_id),
        payload={"from": "resolved", "to": "open"},
    )

    jobs.post_alert_event.defer(audit_entry_id=entry.pk)
    run_jobs()

    topic = messenger.topic_titled(f"#{alert_id} ")
    last_post = messenger.posts_to(topic)[-1]
    assert last_post.text.startswith("State: resolved -> open")
    assert last_post.notify is True
