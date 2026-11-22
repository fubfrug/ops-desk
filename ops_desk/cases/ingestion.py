"""Case ingestion: turn one normalized alert into a case.

Every alert source adapter (Alertmanager first, ADR 0003) maps its own format to a
`NormalizedAlert` and hands it here. Dedup, recovery, and reopen (tickets #6 and #7) extend
this module; adapters do not change.
"""

from __future__ import annotations

from dataclasses import dataclass

from ops_desk.audit.log import record
from ops_desk.cases.models import Case, fingerprint_of
from ops_desk.tenancy.identity import Actor
from ops_desk.tenancy.models import Environment


@dataclass(frozen=True)
class NormalizedAlert:
    """One alert, in the shape case ingestion understands, whatever its source format."""

    alert_name: str
    host: str
    service: str
    severity: str
    title: str
    firing: bool


def ingest(alert: NormalizedAlert, environment: Environment, actor: Actor) -> Case | None:
    """Open a case for a firing alert, and write its audit entry. Return the case.

    A resolved alert opens nothing and returns None (recovery comments are ticket #6).
    Call this inside a `transaction.atomic()` block, so the case and its entry commit
    together.
    """
    if not alert.firing:
        return None
    case = Case.objects.create(
        environment=environment,
        title=alert.title,
        severity=alert.severity,
        fingerprint=fingerprint_of(alert.alert_name, alert.host, alert.service),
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
    return case
