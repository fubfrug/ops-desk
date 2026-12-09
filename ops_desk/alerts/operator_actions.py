"""What a person may do to an alert: comment on it and resolve it. The API and web UI use this.

The caller has already read the alert through the scoping layer, so the user can see it.
This module checks that the user's role may change it.
"""

from __future__ import annotations

from ops_desk.alerts.lifecycle import add_comment, transition
from ops_desk.alerts.models import Alert, AlertState
from ops_desk.tenancy.identity import UserIdentity
from ops_desk.tenancy.models import may_write


class AlertActionForbiddenError(PermissionError):
    """The user may read this alert but their role may not change it."""


class EmptyCommentError(ValueError):
    """The comment has no text."""


def may_work_alert(identity: UserIdentity, alert: Alert) -> bool:
    return may_write(identity.user, alert.environment_id)


def comment_as(identity: UserIdentity, alert: Alert, body: str) -> None:
    """Add the user's comment to the alert.

    Raises:
        AlertActionForbiddenError: the user's role is viewer.
        EmptyCommentError: `body` is empty or only whitespace.
    """
    require_role(identity, alert)
    if not body.strip():
        raise EmptyCommentError("a comment needs text")
    add_comment(alert, identity, body.strip())


def resolve_as(identity: UserIdentity, alert: Alert) -> Alert:
    """Resolve the alert. Return it as stored after the move.

    Raises:
        AlertActionForbiddenError: the user's role is viewer.
        TransitionRefusedError: the alert's state may not move to `resolved`.
    """
    require_role(identity, alert)
    return transition(alert, AlertState.RESOLVED, identity)


def require_role(identity: UserIdentity, alert: Alert) -> None:
    if not may_work_alert(identity, alert):
        raise AlertActionForbiddenError(f"{identity.actor_id} may not change alert {alert.pk}")
