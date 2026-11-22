"""The audit write path. Every write in the core calls `record` with its actor."""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db.models import QuerySet

from ops_desk.audit.models import AuditEntry
from ops_desk.tenancy.identity import Actor, ActorType, Identity
from ops_desk.tenancy.models import Environment
from ops_desk.tenancy.scoping import environment_in_scope, scoped

if TYPE_CHECKING:
    from ops_desk.cases.models import Case

# Case events are audit entries with this target type and the case's primary key as the target
# ID. The timeline and the chat topic find case events by this pair.
CASE_TARGET = "case"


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


def record_on_case(actor: Actor, case: Case, action: str, payload: dict[str, object]) -> AuditEntry:
    """Append one audit entry about `case`, in the case's environment. See `record`."""
    return record(
        actor=actor,
        environment=case.environment,
        action=action,
        target_type=CASE_TARGET,
        target_id=str(case.pk),
        payload=payload,
    )


def record_refused_request(
    *, client_address: str, action: str, payload: dict[str, object]
) -> AuditEntry:
    """Append an entry for a request that was refused before it proved any identity.

    The entry has no environment, because the request named none that it could prove. Its
    actor is `unauthenticated`, identified by the client address. The scoping layer never
    returns these entries, since no identity can read an entry with no environment
    (ADR 0010). Never put the offered credential in `payload`.
    """
    return AuditEntry.objects.create(
        environment=None,
        actor_type=ActorType.UNAUTHENTICATED,
        actor_id=client_address or "unknown",
        action=action,
        target_type="request",
        target_id="",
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
