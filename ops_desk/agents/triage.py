"""Triage one alert: start an agent session, wait for its result, and record it on the alert.

The alert moves `open` -> `triaging` when the session starts and `triaging` ->
`awaiting-human` when it ends, whatever the result (issue #1: slice 1 never acts on its
own). The agent session is the actor of both moves and of the result. Its token dies when
the session ends, because only a running session's token authenticates.

Guards (ticket #12): a session starts only while a concurrency slot is free
(`triage_guards`), in a storm one session covers every waiting alert (`storm`), and a
session that goes over its budget is stopped (`session_budget`).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.urls import reverse

from ops_desk import clock
from ops_desk.agents import configured
from ops_desk.agents.api_keys import AmbiguousApiKeyError, api_key_for
from ops_desk.agents.identity import AgentSessionIdentity
from ops_desk.agents.models import TRIAGE_SCOPES, AgentSession, SessionState
from ops_desk.agents.runtime import AgentRuntimeError, SessionOutcome, SessionRequest
from ops_desk.agents.session_budget import SessionEnd, run_within_budget
from ops_desk.agents.storm import alerts_to_cover, storm_prompt_section
from ops_desk.agents.triage_guards import TRIAGE_JOB, free_session_slots, lock_session_slots
from ops_desk.agents.triage_prompt import triage_prompt
from ops_desk.agents.triage_result import normalized_result
from ops_desk.alerts.lifecycle import add_comment, transition
from ops_desk.alerts.models import Alert, AlertState
from ops_desk.alerts.scoped_reads import lock_alert
from ops_desk.audit.log import AlertAction, record_on_alert
from ops_desk.settings_store.store import current_value
from ops_desk.tenancy.scoping import get_in_scope

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class StartedTriage:
    """A session that started. `refusal` says why it must not run, or is "" if it may."""

    session: AgentSession
    request: SessionRequest
    refusal: str = ""


def run_triage(alert_id: int) -> bool:
    """Triage the alert if it is still `open` and a session slot is free. Return True if it ran.

    An alert that is no longer open was triaged already (a retried or duplicate job) or a
    person took it over, so the job skips it. An alert with no free slot stays `open` and
    waits; the caller queues waiting alerts again when a session ends.
    """
    started = start_triage(alert_id)
    if started is None:
        return False
    if started.refusal:
        end = SessionEnd(SessionOutcome(), failure=started.refusal)
    else:
        end = run_session(started.request)
    finish_triage(started.session, end)
    return True


def start_triage(alert_id: int) -> StartedTriage | None:
    """Start the session if the alert is `open` and a slot is free; otherwise return None."""
    with transaction.atomic():
        alert = lock_alert(TRIAGE_JOB, alert_id)
        if alert.state != AlertState.OPEN:
            logger.info(f"Skipped triage of alert {alert_id}: it is not open")
            return None
        lock_session_slots()
        if free_session_slots() == 0:
            logger.info(f"Triage of alert {alert_id} waits: every agent session slot is taken")
            return None
        return begin_session(alerts_to_cover(alert))


def begin_session(covered: list[Alert]) -> StartedTriage:
    """Open one session for the covered alerts, the first being the one the job is for.

    Every covered alert moves to `triaging`. The session's MCP endpoint is the first alert's.
    """
    lead = covered[0]
    session, token = open_session(covered)
    identity = AgentSessionIdentity(session)
    for alert in covered:
        transition(alert, AlertState.TRIAGING, identity)
    point_grouped_alerts_at_lead(covered, identity)
    try:
        api_key, refusal = api_key_for(lead.environment), ""
    except AmbiguousApiKeyError as error:
        logger.error(f"Agent session {session.pk} will not run: {error}")
        api_key, refusal = "", str(error)
    request = SessionRequest(
        prompt="\n\n".join(
            filter(None, [triage_prompt(lead, identity), storm_prompt_section(covered)])
        ),
        mcp_url=settings.CORE_INTERNAL_URL + reverse("alert-mcp", args=[lead.pk]),
        session_token=token,
        model=session.model,
        token_budget=current_value(lead.environment, "alert_token_budget"),
        time_budget_seconds=60 * current_value(lead.environment, "alert_time_budget_minutes"),
        api_key=api_key,
    )
    return StartedTriage(session, request, refusal)


def point_grouped_alerts_at_lead(covered: list[Alert], identity: AgentSessionIdentity) -> None:
    """Comment on each grouped alert where this triage's tool calls will appear.

    The session's MCP endpoint is the lead alert's, so every tool call lands there (ADR 0021).
    """
    lead = covered[0]
    lead_url = settings.CORE_URL + reverse("alert", args=[lead.pk])
    for alert in covered[1:]:
        body = (
            f"Storm: one triage covers this alert and {len(covered) - 1} others. Its tool calls "
            f"and evidence are on alert #{lead.pk}: {lead_url}"
        )
        add_comment(alert, identity, body)


def open_session(covered: list[Alert]) -> tuple[AgentSession, str]:
    """Create the session and its token, and audit the start on every covered alert."""
    lead = covered[0]
    minutes = current_value(lead.environment, "alert_time_budget_minutes")
    session, token = AgentSession.start(
        alert=lead,
        scopes=TRIAGE_SCOPES,
        model=current_value(lead.environment, "triage_model"),
        expires_at=clock.now() + timedelta(minutes=minutes),
    )
    session.covered_alerts.set(covered)
    payload = {
        "agent_session_id": session.pk,
        "model": session.model,
        "scopes": session.scopes,
        "covered_alerts": [alert.pk for alert in covered],
    }
    for alert in covered:
        record_on_alert(
            AgentSessionIdentity(session), alert, AlertAction.AGENT_SESSION_START, payload
        )
    return session, token


def run_session(request: SessionRequest) -> SessionEnd:
    """Run the session to its end, or until it goes over its budget."""
    try:
        return run_within_budget(configured.agent_runtime().start(request), request)
    except AgentRuntimeError as error:
        logger.error(f"Agent session for {request.mcp_url} failed to run: {error}")
        return SessionEnd(SessionOutcome(), failure=str(error))


def finish_triage(session: AgentSession, end: SessionEnd) -> bool:
    """Record how the session ended, and move every alert it covered to `awaiting-human`.

    Returns False and changes nothing if the session already ended: the triage job and the
    lost-session sweep can both reach a session at the end of its budget.
    """
    outcome = end.outcome
    result = normalized_result(outcome.result, end.failure, end.overrun)
    with transaction.atomic():
        session = get_in_scope(AgentSession.objects.select_for_update(), TRIAGE_JOB, pk=session.pk)
        if session.state != SessionState.RUNNING:
            logger.info(f"Agent session {session.pk} already ended; leaving it as it is")
            return False
        session.state = end.state
        session.ended_at = clock.now()
        session.result = result
        session.transcript = outcome.transcript
        session.tokens_used = outcome.tokens_used
        session.save(update_fields=["state", "ended_at", "result", "transcript", "tokens_used"])
        payload = {"agent_session_id": session.pk, "result": result}
        for alert in session.covered_alerts.select_related("environment").order_by("pk"):
            record_on_alert(
                AgentSessionIdentity(session), alert, AlertAction.TRIAGE_RESULT, payload
            )
            transition(alert, AlertState.AWAITING_HUMAN, AgentSessionIdentity(session))
    return True
