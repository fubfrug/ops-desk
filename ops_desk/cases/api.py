"""JSON API for cases. Every response goes through the scoping layer."""

from __future__ import annotations

from django.http import HttpRequest, JsonResponse

from ops_desk.api_view import api_view
from ops_desk.cases.models import Case
from ops_desk.cases.scoped_reads import case_in_scope, cases_in_scope
from ops_desk.cases.timeline import timeline_for
from ops_desk.tenancy.identity import UserIdentity


def case_as_json(case: Case) -> dict[str, object]:
    return {
        "id": case.pk,
        "environment": case.environment.slug,
        "title": case.title,
        "state": case.state,
        "severity": case.severity,
        "fingerprint": case.fingerprint,
        "alert": {"name": case.alert_name, "host": case.host, "service": case.service},
        "opened_at": case.opened_at.isoformat(),
    }


@api_view
def case_list(request: HttpRequest) -> JsonResponse:
    """List the cases in the user's environments, newest first."""
    cases = cases_in_scope(UserIdentity(request.user))
    return JsonResponse({"cases": [case_as_json(case) for case in cases]})


@api_view
def case_detail(request: HttpRequest, case_id: int) -> JsonResponse:
    """One case, with its timeline of comments and state changes."""
    identity = UserIdentity(request.user)
    case = case_in_scope(identity, case_id)
    return JsonResponse(case_as_json(case) | {"timeline": timeline_for(case, identity)})
