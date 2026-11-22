"""How the API and the web UI read cases. Both go through the scoping layer here."""

from __future__ import annotations

from django.db.models import QuerySet

from ops_desk.cases.models import Case
from ops_desk.tenancy.identity import Identity
from ops_desk.tenancy.scoping import get_in_scope, scoped


def cases_in_scope(identity: Identity) -> QuerySet[Case]:
    """The cases in the environments `identity` may read, newest first."""
    return scoped(Case.objects.select_related("environment"), identity)


def later_cases(case: Case) -> QuerySet[Case]:
    """The cases that link back to `case`, oldest first.

    A linked case always shares its earlier case's environment, so anyone who may read
    `case` may read these.
    """
    return case.later_cases.order_by("opened_at", "id")


def lock_case(identity: Identity, case_id: int) -> Case:
    """Return the case with its row locked for update, or raise `Http404`.

    Call inside a transaction. The lock lasts until the transaction ends.
    """
    return get_in_scope(
        Case.objects.select_for_update().select_related("environment"), identity, pk=case_id
    )


def case_in_scope(identity: Identity, case_id: int) -> Case:
    """Return the case, or raise `Http404` if it is missing or out of scope."""
    return get_in_scope(Case.objects.select_related("environment"), identity, pk=case_id)
