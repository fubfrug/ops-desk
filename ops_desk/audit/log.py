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
    from ops_desk.alerts.models import Alert

logger = logging.getLogger(__name__)

# An alert's timeline entries are audit entries with this target type and the alert's primary
# key as the target ID. The timeline and the chat topic find them by this pair.
ALERT_TARGET = "alert"

# Release 0.1.0 wrote the same entries with target type `case` and actions such as
# `case.transition`. The audit log is never rewritten, so those entries keep their names.
# Readers go through `alert_entries`, `is_alert_entry`, and `alert_action`, which accept both,
# so no reader handles the old names itself (ADR 0024).
_ALERT_TARGETS = (ALERT_TARGET, "case")
_OLD_ACTION_PREFIX = "case."
_ACTION_PREFIX = "alert."


class AlertAction(StrEnum):
    """The actions of an alert's entries. Writers record them; the timeline and chat read them."""

    OPEN = "alert.open"
    TRANSITION = "alert.transition"
    COMMENT = "alert.comment"
    TOOL_CALL = "alert.tool_call"
    TOOL_RESULT = "alert.tool_result"
    TRIAGE_RESULT = "alert.triage_result"
    RUNBOOK_DRAFT_OPENED = "alert.runbook_draft_opened"
    RUNBOOK_DRAFT_MERGED = "alert.runbook_draft_merged"
    RUNBOOK_DRAFT_CLOSED = "alert.runbook_draft_closed"
    RUNBOOK_LINK_DEAD = "alert.runbook_link_dead"
    AGENT_SESSION_START = "agent_session.start"


def alert_entries(
    entries: QuerySet[AuditEntry], alert_pk: int, actions: tuple[AlertAction, ...]
) -> QuerySet[AuditEntry]:
    """The entries about one alert with one of `actions`, including those release 0.1.0 wrote."""
    old_names = [action.replace(_ACTION_PREFIX, _OLD_ACTION_PREFIX, 1) for action in actions]
    return entries.filter(
        target_type__in=_ALERT_TARGETS,
        target_id=str(alert_pk),
        action__in={*actions, *old_names},
    )


def is_alert_entry(entry: AuditEntry) -> bool:
    return entry.target_type in _ALERT_TARGETS


def alert_action(entry: AuditEntry) -> str:
    """The entry's action under this release's name, so `case.comment` reads as `alert.comment`."""
    if entry.action.startswith(_OLD_ACTION_PREFIX):
        return _ACTION_PREFIX + entry.action.removeprefix(_OLD_ACTION_PREFIX)
    return entry.action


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


def record_on_alert(
    actor: Actor, alert: Alert, action: str, payload: dict[str, object]
) -> AuditEntry:
    """Append one audit entry about `alert`, in the alert's environment. See `record`."""
    return record(
        actor=actor,
        environment=alert.environment,
        action=action,
        target_type=ALERT_TARGET,
        target_id=str(alert.pk),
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
