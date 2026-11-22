"""Web UI pages for cases. They read through the same scoping layer as the API."""

from __future__ import annotations

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from ops_desk.cases.lifecycle import TRANSITIONS, TransitionRefusedError
from ops_desk.cases.models import Case, CaseState
from ops_desk.cases.operator_actions import (
    CaseActionForbiddenError,
    EmptyCommentError,
    comment_as,
    may_work_case,
    resolve_as,
)
from ops_desk.cases.scoped_reads import case_in_scope, cases_in_scope, later_cases
from ops_desk.cases.timeline import timeline_for
from ops_desk.runbooks.drafts import runbook_link
from ops_desk.tenancy.identity import UserIdentity

PAGE_SIZE = 200
ROLE_REFUSAL = "Your role may not change cases."


def case_list_page(request: HttpRequest) -> HttpResponse:
    """Show the newest cases. `LoginRequiredMiddleware` guards this page."""
    cases = cases_in_scope(UserIdentity(request.user))[:PAGE_SIZE]
    return render(request, "cases/list.html", {"cases": cases})


def case_page(request: HttpRequest, case_id: int) -> HttpResponse:
    """Show one case and its timeline. A missing or out-of-scope case is a plain 404."""
    case = case_in_scope(UserIdentity(request.user), case_id)
    return render_case(request, case)


@require_POST
def comment_from_form(request: HttpRequest, case_id: int) -> HttpResponse:
    identity = UserIdentity(request.user)
    case = case_in_scope(identity, case_id)
    try:
        comment_as(identity, case, request.POST.get("body", ""))
    except CaseActionForbiddenError:
        return render_case(request, case, error=ROLE_REFUSAL, status=403)
    except EmptyCommentError as error:
        return render_case(request, case, error=str(error), status=400)
    return redirect("case", case_id=case.pk)


@require_POST
def resolve_from_form(request: HttpRequest, case_id: int) -> HttpResponse:
    identity = UserIdentity(request.user)
    case = case_in_scope(identity, case_id)
    try:
        resolve_as(identity, case)
    except CaseActionForbiddenError:
        return render_case(request, case, error=ROLE_REFUSAL, status=403)
    except TransitionRefusedError as error:
        return render_case(request, case, error=str(error), status=409)
    return redirect("case", case_id=case.pk)


def render_case(
    request: HttpRequest, case: Case, error: str | None = None, status: int = 200
) -> HttpResponse:
    identity = UserIdentity(request.user)
    can_change = may_work_case(identity, case)
    sessions = list(case.covering_sessions.all())
    context = {
        "case": case,
        "timeline": timeline_for(case, identity),
        "later_cases": later_cases(case),
        "runbook": runbook_link(case),
        "agent_sessions": sessions,
        "latest_triage": next((session.result for session in reversed(sessions)), None),
        "can_comment": can_change,
        "can_resolve": can_change and CaseState.RESOLVED in TRANSITIONS[CaseState(case.state)],
        "error": error,
    }
    return render(request, "cases/detail.html", context, status=status)
