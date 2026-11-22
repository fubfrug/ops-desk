"""Triage one case: start an agent session, wait for its result, and record it on the case.

The case moves `open` -> `triaging` when the session starts and `triaging` ->
`awaiting-human` when it ends, whatever the result (issue #1: slice 1 never acts on its
own). The agent session is the actor of both moves and of the result. Its token dies when
the session ends, because only a running session's token authenticates.

Ticket #12 adds the guards around the session: concurrency, budget, and storms.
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
from ops_desk.agents.identity import AgentSessionIdentity
from ops_desk.agents.models import TRIAGE_SCOPES, AgentSession, SessionState
from ops_desk.agents.runtime import AgentRuntimeError, SessionOutcome, SessionRequest
from ops_desk.agents.triage_prompt import triage_prompt
from ops_desk.agents.triage_result import normalized_result
from ops_desk.audit.log import record
from ops_desk.cases.lifecycle import transition
from ops_desk.cases.models import Case, CaseState
from ops_desk.settings_store.store import current_value

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class StartedTriage:
    session: AgentSession
    request: SessionRequest


def run_triage(case_id: int) -> None:
    """Triage the case if it is still `open`; otherwise do nothing.

    A case that is no longer open was triaged already (a retried or duplicate job) or a
    person took it over, so the job skips it.
    """
    started = start_triage(case_id)
    if started is None:
        logger.info(f"Skipped triage of case {case_id}: it is not open")
        return
    outcome, failure = run_session(started.request)
    finish_triage(started.session, outcome, failure)


def start_triage(case_id: int) -> StartedTriage | None:
    with transaction.atomic():
        case = Case.objects.select_for_update().select_related("environment").get(pk=case_id)
        if case.state != CaseState.OPEN:
            return None
        session, token = open_session(case)
        identity = AgentSessionIdentity(session)
        transition(case, CaseState.TRIAGING, identity)
        request = SessionRequest(
            prompt=triage_prompt(case, identity),
            mcp_url=settings.CORE_URL + reverse("case-mcp", args=[case.pk]),
            session_token=token,
            model=session.model,
            token_budget=current_value(case.environment, "case_token_budget"),
            time_budget_seconds=60 * current_value(case.environment, "case_time_budget_minutes"),
        )
    return StartedTriage(session, request)


def open_session(case: Case) -> tuple[AgentSession, str]:
    """Create the session and its token, and audit the start with the session's scopes."""
    minutes = current_value(case.environment, "case_time_budget_minutes")
    session, token = AgentSession.start(
        case=case,
        scopes=TRIAGE_SCOPES,
        model=current_value(case.environment, "triage_model"),
        expires_at=clock.now() + timedelta(minutes=minutes),
    )
    payload = {"agent_session_id": session.pk, "model": session.model, "scopes": session.scopes}
    audit_on_case(session, "agent_session.start", payload)
    return session, token


def run_session(request: SessionRequest) -> tuple[SessionOutcome, str]:
    """Run the session to its end. Return the outcome, and why it failed (empty if it ran)."""
    try:
        return configured.agent_runtime().start(request).wait(), ""
    except AgentRuntimeError as error:
        logger.error(f"Agent session for {request.mcp_url} failed to run: {error}")
        return SessionOutcome(result=None, transcript="", tokens_used=0), str(error)


def finish_triage(session: AgentSession, outcome: SessionOutcome, failure: str) -> None:
    result = normalized_result(outcome.result, failure)
    with transaction.atomic():
        session.state = SessionState.FAILED if failure else SessionState.FINISHED
        session.ended_at = clock.now()
        session.result = result
        session.transcript = outcome.transcript
        session.tokens_used = outcome.tokens_used
        session.save(update_fields=["state", "ended_at", "result", "transcript", "tokens_used"])
        payload = {"agent_session_id": session.pk, "result": result}
        audit_on_case(session, "case.triage_result", payload)
        transition(session.case, CaseState.AWAITING_HUMAN, AgentSessionIdentity(session))


def audit_on_case(session: AgentSession, action: str, payload: dict[str, object]) -> None:
    record(
        actor=AgentSessionIdentity(session),
        environment=session.environment,
        action=action,
        target_type="case",
        target_id=str(session.case_id),
        payload=payload,
    )
