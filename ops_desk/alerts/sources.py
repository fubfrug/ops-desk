"""Create an alert source on behalf of an actor, and audit it in the same transaction."""

from __future__ import annotations

from django.db import transaction

from ops_desk.alerts.models import AlertSource
from ops_desk.audit.log import record
from ops_desk.tenancy.identity import Actor
from ops_desk.tenancy.models import Environment


def create_alert_source(
    actor: Actor, environment: Environment, name: str
) -> tuple[AlertSource, str]:
    """Create a source with a new token. Return the source and the token, which is shown once.

    The caller has already checked that the actor may add alert sources to `environment`.
    """
    with transaction.atomic():
        source, token = AlertSource.issue(environment=environment, name=name)
        record(
            actor=actor,
            environment=environment,
            action="alert_source.create",
            target_type="alert_source",
            target_id=str(source.pk),
            payload={"name": source.name},
        )
    return source, token
