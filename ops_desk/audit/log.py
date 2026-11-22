"""The audit write path. Every write in the core calls `record` with its actor."""

from __future__ import annotations

from django.db.models import QuerySet

from ops_desk.audit.models import AuditEntry
from ops_desk.tenancy.identity import Actor, Identity
from ops_desk.tenancy.models import Environment
from ops_desk.tenancy.scoping import environment_in_scope, scoped


class MissingActorError(ValueError):
    """An audit write named no actor. Every write must say who made it."""


def record(
    *,
    actor: Actor | None,
    environment: Environment,
    action: str,
    target_type: str,
    target_id: str,
    payload: dict[str, object],
) -> AuditEntry:
    """Append one audit entry.

    Call this inside the same `transaction.atomic()` block as the write it describes, so a
    rolled-back write leaves no entry behind.

    Raises:
        MissingActorError: `actor` is None or has an empty ID.
    """
    if actor is None or not actor.actor_id:
        raise MissingActorError(f"audit entry for {action!r} names no actor")
    return AuditEntry.objects.create(
        environment=environment,
        actor_type=actor.actor_type,
        actor_id=actor.actor_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        payload=payload,
    )


def entries_in_scope(
    identity: Identity, environment_slug: str | None = None
) -> QuerySet[AuditEntry]:
    """Audit entries from the environments `identity` may read, newest first.

    Raises:
        Http404: `environment_slug` names an environment the identity may not read.
    """
    entries = scoped(AuditEntry.objects.select_related("environment"), identity)
    if environment_slug is None:
        return entries
    return entries.filter(environment=environment_in_scope(identity, environment_slug))
