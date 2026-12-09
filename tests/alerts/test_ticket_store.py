"""The built-in ticket store mirrors each alert's title, status, severity, and comments.

These tests read the ticket back through the ticket store seam (ADR 0003), which is the
interface a second adapter would implement.
"""

from __future__ import annotations

import json

from alertmanager_payloads import alertmanager_alert, open_alert, post_webhook, webhook_body
from django.contrib.auth.models import User
from django.test import Client

from ops_desk.alerts.models import Alert
from ops_desk.tenancy.models import Environment
from ops_desk.tickets.configured import ticket_store
from ops_desk.tickets.seam import TicketView


def test_opening_an_alert_creates_its_ticket(client: Client, staging_source_token: str) -> None:
    alert_id = open_alert(client, staging_source_token, severity="page")

    ticket = ticket_store().ticket(Alert.objects.get(pk=alert_id))

    assert ticket == TicketView(title="DiskFull on web-1", status="open", severity="page")


def test_resolving_mirrors_the_status(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    alert_id = open_alert(client, staging_source_token)
    client.force_login(staging_user)
    client.post(f"/api/alerts/{alert_id}/resolve/")

    ticket = ticket_store().ticket(Alert.objects.get(pk=alert_id))

    assert ticket.status == "resolved"


def test_every_comment_lands_in_the_ticket_store(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    alert_id = open_alert(client, staging_source_token)
    post_webhook(
        client,
        webhook_body(alertmanager_alert(starts_at="2026-11-22T11:00:00Z")),
        staging_source_token,
    )
    post_webhook(client, webhook_body(alertmanager_alert(status="resolved")), staging_source_token)
    client.force_login(staging_user)
    client.post(
        f"/api/alerts/{alert_id}/comments/",
        data=json.dumps({"body": "on it"}),
        content_type="application/json",
    )

    comments = ticket_store().comments(Alert.objects.get(pk=alert_id))

    assert [comment.author_type for comment in comments] == ["alert_source", "alert_source", "user"]
    assert comments[-1].body == "on it"


def test_alert_without_a_ticket_reads_as_none(staging: Environment) -> None:
    alert = Alert.objects.create(environment=staging, title="manual")

    assert ticket_store().ticket(alert) is None
