"""JSON API for cases. Every response goes through the scoping layer."""

from __future__ import annotations

import json

from django.http import HttpRequest, JsonResponse
from django.views.decorators.http import require_POST

from ops_desk.agents.models import AgentSession
from ops_desk.api_view import api_view
from ops_desk.cases.lifecycle import TransitionRefusedError
from ops_desk.cases.models import Case
from ops_desk.cases.operator_actions import (
    CaseActionForbiddenError,
    EmptyCommentError,
    comment_as,
    resolve_as,
)
from ops_desk.cases.scoped_reads import case_in_scope, cases_in_scope, later_cases
from ops_desk.cases.timeline import timeline_for
from ops_desk.runbooks.drafts import runbook_link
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
        "runbook_url": case.runbook_url,
        "runbook": runbook_link(case),
    }


def agent_session_as_json(session: AgentSession) -> dict[str, object]:
    return {
        "id": session.pk,
        "state": session.state,
        "model": session.model,
        "scopes": session.scopes,
        "started_at": session.started_at.isoformat(),
        "ended_at": session.ended_at.isoformat() if session.ended_at else None,
        "tokens_used": session.tokens_used,
        "result": session.result,
        "transcript": session.transcript,
    }


@api_view
def case_list(request: HttpRequest) -> JsonResponse:
    """List the cases in the user's environments, newest first."""
    cases = cases_in_scope(UserIdentity(request.user))
    return JsonResponse({"cases": [case_as_json(case) for case in cases]})


@api_view
def case_detail(request: HttpRequest, case_id: int) -> JsonResponse:
    """One case, with its timeline, agent sessions, and the earlier and later case IDs."""
    identity = UserIdentity(request.user)
    case = case_in_scope(identity, case_id)
    details = {
        "earlier_case": case.earlier_case_id,
        "later_cases": [later.pk for later in later_cases(case)],
        "timeline": timeline_for(case, identity),
        "agent_sessions": [
            agent_session_as_json(session) for session in case.covering_sessions.all()
        ],
    }
    return JsonResponse(case_as_json(case) | details)


@api_view
@require_POST
def case_comment(request: HttpRequest, case_id: int) -> JsonResponse:
    """Add a comment. The body is `{"body": "..."}`. Answers 201, 400, 403, or 404."""
    identity = UserIdentity(request.user)
    case = case_in_scope(identity, case_id)
    try:
        body = json.loads(request.body)["body"]
    except ValueError, TypeError, KeyError:
        return JsonResponse({"error": 'body must be JSON like {"body": "..."}'}, status=400)
    if not isinstance(body, str):
        return JsonResponse({"error": "the comment must be a string"}, status=400)
    try:
        comment_as(identity, case, body)
    except CaseActionForbiddenError:
        return JsonResponse({"error": "your role may not change cases"}, status=403)
    except EmptyCommentError as error:
        return JsonResponse({"error": str(error)}, status=400)
    return JsonResponse({"timeline": timeline_for(case, identity)}, status=201)


@api_view
@require_POST
def case_resolve(request: HttpRequest, case_id: int) -> JsonResponse:
    """Resolve the case. Answers 200 with the case, 403, 404, or 409 if its state forbids it."""
    identity = UserIdentity(request.user)
    case = case_in_scope(identity, case_id)
    try:
        case = resolve_as(identity, case)
    except CaseActionForbiddenError:
        return JsonResponse({"error": "your role may not change cases"}, status=403)
    except TransitionRefusedError as error:
        return JsonResponse({"error": str(error), "state": error.from_state}, status=409)
    return JsonResponse(case_as_json(case))
