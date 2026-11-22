"""What a person may do to a case: comment on it and resolve it. The API and web UI use this.

The caller has already read the case through the scoping layer, so the user can see it.
This module checks that the user's role may change it.
"""

from __future__ import annotations

from ops_desk.cases.lifecycle import add_comment, transition
from ops_desk.cases.models import Case, CaseState
from ops_desk.tenancy.identity import UserIdentity
from ops_desk.tenancy.models import EnvironmentRole, Role

# Roles that may comment on and resolve cases. A viewer may only read them.
ROLES_THAT_WORK_CASES = (Role.OPERATOR, Role.APPROVER)


class CaseActionForbiddenError(PermissionError):
    """The user may read this case but their role may not change it."""


class EmptyCommentError(ValueError):
    """The comment has no text."""


def may_work_case(identity: UserIdentity, case: Case) -> bool:
    return EnvironmentRole.objects.filter(
        user=identity.user, environment_id=case.environment_id, role__in=ROLES_THAT_WORK_CASES
    ).exists()


def comment_as(identity: UserIdentity, case: Case, body: str) -> None:
    """Add the user's comment to the case.

    Raises:
        CaseActionForbiddenError: the user's role is viewer.
        EmptyCommentError: `body` is empty or only whitespace.
    """
    require_role(identity, case)
    if not body.strip():
        raise EmptyCommentError("a comment needs text")
    add_comment(case, identity, body.strip())


def resolve_as(identity: UserIdentity, case: Case) -> Case:
    """Resolve the case. Return it as stored after the move.

    Raises:
        CaseActionForbiddenError: the user's role is viewer.
        TransitionRefusedError: the case's state may not move to `resolved`.
    """
    require_role(identity, case)
    return transition(case, CaseState.RESOLVED, identity)


def require_role(identity: UserIdentity, case: Case) -> None:
    if not may_work_case(identity, case):
        raise CaseActionForbiddenError(f"{identity.actor_id} may not change case {case.pk}")
