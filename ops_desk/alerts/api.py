"""JSON API for alerts. Every response goes through the scoping layer."""

from __future__ import annotations

import json

from django.http import HttpRequest, JsonResponse
from django.views.decorators.http import require_POST

from ops_desk.agents.models import AgentSession
from ops_desk.alerts.lifecycle import TransitionRefusedError
from ops_desk.alerts.models import Alert
from ops_desk.alerts.operator_actions import (
    AlertActionForbiddenError,
    EmptyCommentError,
    comment_as,
    resolve_as,
)
from ops_desk.alerts.scoped_reads import alert_in_scope, alerts_in_scope, later_alerts
from ops_desk.alerts.timeline import timeline_for
from ops_desk.api_view import api_view
from ops_desk.runbooks.drafts import runbook_link
from ops_desk.tenancy.identity import UserIdentity


def alert_as_json(alert: Alert) -> dict[str, object]:
    return {
        "id": alert.pk,
        "environment": alert.environment.slug,
        "title": alert.title,
        "state": alert.state,
        "severity": alert.severity,
        "fingerprint": alert.fingerprint,
        "alert": {"name": alert.alert_name, "host": alert.host, "service": alert.service},
        "opened_at": alert.opened_at.isoformat(),
        "runbook_url": alert.runbook_url,
        "runbook": runbook_link(alert),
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
def alert_list(request: HttpRequest) -> JsonResponse:
    """List the alerts in the user's environments, newest first."""
    alerts = alerts_in_scope(UserIdentity(request.user))
    return JsonResponse({"alerts": [alert_as_json(alert) for alert in alerts]})


@api_view
def alert_detail(request: HttpRequest, alert_id: int) -> JsonResponse:
    """One alert, with its timeline, agent sessions, and the earlier and later alert IDs."""
    identity = UserIdentity(request.user)
    alert = alert_in_scope(identity, alert_id)
    details = {
        "earlier_alert": alert.earlier_alert_id,
        "later_alerts": [later.pk for later in later_alerts(alert)],
        "timeline": timeline_for(alert, identity),
        "agent_sessions": [
            agent_session_as_json(session) for session in alert.covering_sessions.all()
        ],
    }
    return JsonResponse(alert_as_json(alert) | details)


@api_view
@require_POST
def alert_comment(request: HttpRequest, alert_id: int) -> JsonResponse:
    """Add a comment. The body is `{"body": "..."}`. Answers 201, 400, 403, or 404."""
    identity = UserIdentity(request.user)
    alert = alert_in_scope(identity, alert_id)
    try:
        body = json.loads(request.body)["body"]
    except ValueError, TypeError, KeyError:
        return JsonResponse({"error": 'body must be JSON like {"body": "..."}'}, status=400)
    if not isinstance(body, str):
        return JsonResponse({"error": "the comment must be a string"}, status=400)
    try:
        comment_as(identity, alert, body)
    except AlertActionForbiddenError:
        return JsonResponse({"error": "your role may not change alerts"}, status=403)
    except EmptyCommentError as error:
        return JsonResponse({"error": str(error)}, status=400)
    return JsonResponse({"timeline": timeline_for(alert, identity)}, status=201)


@api_view
@require_POST
def alert_resolve(request: HttpRequest, alert_id: int) -> JsonResponse:
    """Resolve the alert. Answers 200 with the alert, 403, 404, or 409 if its state forbids it."""
    identity = UserIdentity(request.user)
    alert = alert_in_scope(identity, alert_id)
    try:
        alert = resolve_as(identity, alert)
    except AlertActionForbiddenError:
        return JsonResponse({"error": "your role may not change alerts"}, status=403)
    except TransitionRefusedError as error:
        return JsonResponse({"error": str(error), "state": error.from_state}, status=409)
    return JsonResponse(alert_as_json(alert))
