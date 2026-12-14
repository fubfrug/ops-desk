"""Event ingestion: turn one normalized event into a new alert or a comment on a live alert.

Every alert source adapter (Alertmanager first, ADR 0003) maps its own format to a
`NormalizedEvent` and hands it here. Reopen inside the autoclose window and linking after
close live here too (ADR 0013); adapters do not change.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from django.db import transaction
from django.db.models import F

from ops_desk import jobs
from ops_desk.alerts.autoclose import close_if_expired
from ops_desk.alerts.lifecycle import add_comment, transition
from ops_desk.alerts.models import Alert, AlertState, Event, fingerprint_of
from ops_desk.audit.log import AlertAction, record_on_alert
from ops_desk.database_locks import hold_transaction_lock
from ops_desk.tenancy.identity import Actor
from ops_desk.tenancy.models import Environment
from ops_desk.tickets.configured import ticket_store


@dataclass(frozen=True)
class NormalizedEvent:
    """One event, in the shape alert ingestion understands, whatever its source format.

    `source_alert_id` is the source's own ID for the alert (Alertmanager's `fingerprint`).
    With `starts_at` and `firing` it identifies one event, so a retried delivery is a no-op.
    It is not the alert fingerprint, which `fingerprint_of` builds from name, host, service.
    `runbook_url` comes from the alert rule's `runbook_url` annotation; empty if it has none.
    """

    alert_name: str
    host: str
    service: str
    severity: str
    title: str
    firing: bool
    source_alert_id: str
    starts_at: datetime
    runbook_url: str = ""

    @property
    def fingerprint(self) -> str:
        return fingerprint_of(self.alert_name, self.host, self.service)


@dataclass(frozen=True)
class Ingested:
    """What one event did: opened `alert`, or (`opened` False) commented on it."""

    alert: Alert
    opened: bool


def ingest(event: NormalizedEvent, environment: Environment, actor: Actor) -> Ingested | None:
    """Apply one event, write its audit entries, and return what it did.

    A firing event comments on the live (not closed) alert with the same fingerprint, and
    reopens it if it was resolved. With no live alert, the firing opens a new alert linked to
    the most recent closed one. A recovery comments on the live alert. An event already
    received, or a recovery with no live alert, does nothing and returns None.
    """
    with transaction.atomic():
        lock_fingerprint(environment, event.fingerprint)
        if already_received(event, environment):
            return None
        outcome = apply(event, alert_to_update(event, environment), environment, actor)
        Event.objects.create(
            environment=environment,
            source_alert_id=event.source_alert_id,
            starts_at=event.starts_at,
            firing=event.firing,
            alert=outcome.alert if outcome else None,
        )
    return outcome


def lock_fingerprint(environment: Environment, fingerprint: str) -> None:
    """Hold a transaction lock on this fingerprint, so concurrent deliveries dedup in order."""
    hold_transaction_lock(f"alert-fingerprint:{environment.pk}:{fingerprint}")


def already_received(event: NormalizedEvent, environment: Environment) -> bool:
    return Event.objects.filter(
        environment=environment,
        source_alert_id=event.source_alert_id,
        starts_at=event.starts_at,
        firing=event.firing,
    ).exists()


def alert_to_update(event: NormalizedEvent, environment: Environment) -> Alert | None:
    """The live alert this event lands on, or None.

    If the autoclose job has not yet closed a resolved alert whose window has ended, a firing
    closes it here first, so the firing opens a new linked alert instead of reopening it.
    """
    alert = live_alert(environment, event.fingerprint)
    if alert is not None and event.firing and close_if_expired(alert):
        return None
    return alert


def live_alert(environment: Environment, fingerprint: str) -> Alert | None:
    """The newest alert with this fingerprint that is not closed, or None."""
    alerts = Alert.objects.filter(environment=environment, fingerprint=fingerprint)
    return alerts.exclude(state=AlertState.CLOSED).select_related("environment").first()


def latest_closed_alert(environment: Environment, fingerprint: str) -> Alert | None:
    alerts = Alert.objects.filter(environment=environment, fingerprint=fingerprint)
    return alerts.filter(state=AlertState.CLOSED).first()


def apply(
    event: NormalizedEvent, alert: Alert | None, environment: Environment, actor: Actor
) -> Ingested | None:
    if alert is None and event.firing:
        return Ingested(open_alert(event, environment, actor), opened=True)
    if alert is None:
        return None
    if event.firing:
        add_repeat_comment(alert, event, actor)
        if alert.state == AlertState.RESOLVED:
            transition(alert, AlertState.OPEN, actor)
            jobs.queue_triage(alert)
    else:
        started = event.starts_at.isoformat()
        add_comment(alert, actor, f"recovered: the alert that started at {started} stopped firing")
    return Ingested(alert, opened=False)


def open_alert(event: NormalizedEvent, environment: Environment, actor: Actor) -> Alert:
    alert = Alert.objects.create(
        environment=environment,
        title=event.title,
        severity=event.severity,
        fingerprint=event.fingerprint,
        alert_name=event.alert_name,
        host=event.host,
        service=event.service,
        earlier_alert=latest_closed_alert(environment, event.fingerprint),
        runbook_url=event.runbook_url,
    )
    record_on_alert(
        actor,
        alert,
        AlertAction.OPEN,
        {
            "fingerprint": alert.fingerprint,
            "severity": alert.severity,
            "earlier_alert": alert.earlier_alert_id,
        },
    )
    ticket_store().mirror(alert)
    jobs.queue_triage(alert)
    return alert


def add_repeat_comment(alert: Alert, event: NormalizedEvent, actor: Actor) -> None:
    Alert.objects.filter(pk=alert.pk).update(firing_count=F("firing_count") + 1)
    alert.refresh_from_db(fields=["firing_count"])
    started = event.starts_at.isoformat()
    add_comment(alert, actor, f"fired again (count {alert.firing_count}), started at {started}")
