"""Case ingestion: turn one normalized alert into a new case or a comment on a live case.

Every alert source adapter (Alertmanager first, ADR 0003) maps its own format to a
`NormalizedAlert` and hands it here. Reopen inside the autoclose window and linking after
close (ticket #7) extend this module; adapters do not change.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from django.db import connection, transaction
from django.db.models import F

from ops_desk.audit.log import record
from ops_desk.cases.lifecycle import add_comment
from ops_desk.cases.models import Case, CaseState, ReceivedAlert, fingerprint_of
from ops_desk.tenancy.identity import Actor
from ops_desk.tenancy.models import Environment
from ops_desk.tickets.configured import ticket_store


@dataclass(frozen=True)
class NormalizedAlert:
    """One alert, in the shape case ingestion understands, whatever its source format.

    `source_alert_id` is the source's own ID for the alert (Alertmanager's `fingerprint`).
    With `starts_at` and `firing` it identifies one event, so a retried delivery is a no-op.
    It is not the case fingerprint, which `fingerprint_of` builds from name, host, service.
    """

    alert_name: str
    host: str
    service: str
    severity: str
    title: str
    firing: bool
    source_alert_id: str
    starts_at: datetime

    @property
    def fingerprint(self) -> str:
        return fingerprint_of(self.alert_name, self.host, self.service)


@dataclass(frozen=True)
class Ingested:
    """What one alert did: opened `case`, or (`opened` False) commented on it."""

    case: Case
    opened: bool


def ingest(alert: NormalizedAlert, environment: Environment, actor: Actor) -> Ingested | None:
    """Apply one alert event, write its audit entries, and return what it did.

    A firing alert opens a case, or comments on the live (not closed) case with the same
    fingerprint. A recovery comments on the live case. An event already received, or a
    recovery with no live case, does nothing and returns None.
    """
    with transaction.atomic():
        lock_fingerprint(environment, alert.fingerprint)
        if already_received(alert, environment):
            return None
        outcome = apply(alert, live_case(environment, alert.fingerprint), environment, actor)
        ReceivedAlert.objects.create(
            environment=environment,
            source_alert_id=alert.source_alert_id,
            starts_at=alert.starts_at,
            firing=alert.firing,
            case=outcome.case if outcome else None,
        )
    return outcome


def lock_fingerprint(environment: Environment, fingerprint: str) -> None:
    """Hold a transaction lock on this fingerprint, so concurrent deliveries dedup in order."""
    key = f"case-fingerprint:{environment.pk}:{fingerprint}"
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", [key])


def already_received(alert: NormalizedAlert, environment: Environment) -> bool:
    return ReceivedAlert.objects.filter(
        environment=environment,
        source_alert_id=alert.source_alert_id,
        starts_at=alert.starts_at,
        firing=alert.firing,
    ).exists()


def live_case(environment: Environment, fingerprint: str) -> Case | None:
    """The newest case with this fingerprint that is not closed, or None."""
    cases = Case.objects.filter(environment=environment, fingerprint=fingerprint)
    return cases.exclude(state=CaseState.CLOSED).select_related("environment").first()


def apply(
    alert: NormalizedAlert, case: Case | None, environment: Environment, actor: Actor
) -> Ingested | None:
    if case is None and alert.firing:
        return Ingested(open_case(alert, environment, actor), opened=True)
    if case is None:
        return None
    if alert.firing:
        add_repeat_comment(case, alert, actor)
    else:
        started = alert.starts_at.isoformat()
        add_comment(case, actor, f"recovered: the alert that started at {started} stopped firing")
    return Ingested(case, opened=False)


def open_case(alert: NormalizedAlert, environment: Environment, actor: Actor) -> Case:
    case = Case.objects.create(
        environment=environment,
        title=alert.title,
        severity=alert.severity,
        fingerprint=alert.fingerprint,
        alert_name=alert.alert_name,
        host=alert.host,
        service=alert.service,
    )
    record(
        actor=actor,
        environment=environment,
        action="case.open",
        target_type="case",
        target_id=str(case.pk),
        payload={"fingerprint": case.fingerprint, "severity": case.severity},
    )
    ticket_store().mirror(case)
    return case


def add_repeat_comment(case: Case, alert: NormalizedAlert, actor: Actor) -> None:
    Case.objects.filter(pk=case.pk).update(firing_count=F("firing_count") + 1)
    case.refresh_from_db(fields=["firing_count"])
    started = alert.starts_at.isoformat()
    add_comment(case, actor, f"fired again (count {case.firing_count}), started at {started}")
