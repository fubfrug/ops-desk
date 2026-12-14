"""Web UI pages for alerts. They read through the same scoping layer as the API."""

from __future__ import annotations

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from ops_desk.alerts.lifecycle import TRANSITIONS, TransitionRefusedError
from ops_desk.alerts.models import Alert, AlertState
from ops_desk.alerts.operator_actions import (
    AlertActionForbiddenError,
    EmptyCommentError,
    comment_as,
    may_work_alert,
    resolve_as,
)
from ops_desk.alerts.scoped_reads import alert_in_scope, alerts_in_scope, later_alerts
from ops_desk.alerts.timeline import timeline_for
from ops_desk.runbooks.drafts import runbook_link
from ops_desk.tenancy.identity import UserIdentity

PAGE_SIZE = 200
ROLE_REFUSAL = "Your role may not change alerts."


def alert_list_page(request: HttpRequest) -> HttpResponse:
    """Show the newest alerts. `LoginRequiredMiddleware` guards this page."""
    alerts = alerts_in_scope(UserIdentity(request.user))[:PAGE_SIZE]
    return render(request, "alerts/list.html", {"alerts": alerts})


def alert_page(request: HttpRequest, alert_id: int) -> HttpResponse:
    """Show one alert and its timeline. A missing or out-of-scope alert is a plain 404."""
    alert = alert_in_scope(UserIdentity(request.user), alert_id)
    return render_alert(request, alert)


@require_POST
def comment_from_form(request: HttpRequest, alert_id: int) -> HttpResponse:
    identity = UserIdentity(request.user)
    alert = alert_in_scope(identity, alert_id)
    try:
        comment_as(identity, alert, request.POST.get("body", ""))
    except AlertActionForbiddenError:
        return render_alert(request, alert, error=ROLE_REFUSAL, status=403)
    except EmptyCommentError as error:
        return render_alert(request, alert, error=str(error), status=400)
    return redirect("alert", alert_id=alert.pk)


@require_POST
def resolve_from_form(request: HttpRequest, alert_id: int) -> HttpResponse:
    identity = UserIdentity(request.user)
    alert = alert_in_scope(identity, alert_id)
    try:
        resolve_as(identity, alert)
    except AlertActionForbiddenError:
        return render_alert(request, alert, error=ROLE_REFUSAL, status=403)
    except TransitionRefusedError as error:
        return render_alert(request, alert, error=str(error), status=409)
    return redirect("alert", alert_id=alert.pk)


def render_alert(
    request: HttpRequest, alert: Alert, error: str | None = None, status: int = 200
) -> HttpResponse:
    identity = UserIdentity(request.user)
    can_change = may_work_alert(identity, alert)
    sessions = list(alert.covering_sessions.all())
    context = {
        "alert": alert,
        "timeline": timeline_for(alert, identity),
        "later_alerts": later_alerts(alert),
        "runbook": runbook_link(alert),
        "agent_sessions": sessions,
        "latest_triage": next((session.result for session in reversed(sessions)), None),
        "can_comment": can_change,
        "can_resolve": can_change and AlertState.RESOLVED in TRANSITIONS[AlertState(alert.state)],
        "error": error,
    }
    return render(request, "alerts/detail.html", context, status=status)
