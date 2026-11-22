"""The audit write path. Every write in the core calls `record` with its actor."""

from __future__ import annotations

import logging
from enum import StrEnum
from typing import TYPE_CHECKING

from django.db.models import QuerySet
from django.http import HttpRequest

from ops_desk.audit.models import AuditEntry
from ops_desk.tenancy.identity import Actor, ActorType, Identity
from ops_desk.tenancy.models import Environment
from ops_desk.tenancy.scoping import environment_in_scope, scoped

if TYPE_CHECKING:
    from ops_desk.cases.models import Case

logger = logging.getLogger(__name__)

# Case events are audit entries with this target type and the case's primary key as the target
# ID. The timeline and the chat topic find case events by this pair.
CASE_TARGET = "case"


class CaseAction(StrEnum):
    """The actions of case events. Writers record them, and the timeline and chat read them."""

    OPEN = "case.open"
    TRANSITION = "case.transition"
    COMMENT = "case.comment"
    TOOL_CALL = "case.tool_call"
    TOOL_RESULT = "case.tool_result"
    TRIAGE_RESULT = "case.triage_result"
    RUNBOOK_DRAFT_OPENED = "case.runbook_draft_opened"
    RUNBOOK_DRAFT_MERGED = "case.runbook_draft_merged"
    RUNBOOK_DRAFT_CLOSED = "case.runbook_draft_closed"
    RUNBOOK_LINK_DEAD = "case.runbook_link_dead"
    AGENT_SESSION_START = "agent_session.start"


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


def client_address(request: HttpRequest) -> str:
    return request.META.get("REMOTE_ADDR", "")


def audit_refused_request(request: HttpRequest, action: str, reason: str) -> AuditEntry:
    """Log a refused unauthenticated request and audit it, as ADR 0010 requires.

    The payload is the reason and the path. Neither the log line nor the entry holds the
    offered credential, so never pass it in `reason`.
    """
    address = client_address(request)
    logger.warning(f"Refused {action} for {request.path} from {address}: {reason}")
    payload: dict[str, object] = {"reason": reason, "path": request.path}
    return record_refused_request(client_address=address, action=action, payload=payload)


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
