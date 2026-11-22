"""Triage one case: start an agent session, wait for its result, and record it on the case.

The case moves `open` -> `triaging` when the session starts and `triaging` ->
`awaiting-human` when it ends, whatever the result (issue #1: slice 1 never acts on its
own). The agent session is the actor of both moves and of the result. Its token dies when
the session ends, because only a running session's token authenticates.

Guards (ticket #12): a session starts only while a concurrency slot is free
(`triage_guards`), in a storm one session covers every waiting case (`storm`), and a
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
from ops_desk.agents.storm import cases_to_cover, storm_prompt_section
from ops_desk.agents.triage_guards import TRIAGE_JOB, free_session_slots, lock_session_slots
from ops_desk.agents.triage_prompt import triage_prompt
from ops_desk.agents.triage_result import normalized_result
from ops_desk.audit.log import CaseAction, record_on_case
from ops_desk.cases.lifecycle import add_comment, transition
from ops_desk.cases.models import Case, CaseState
from ops_desk.cases.scoped_reads import lock_case
from ops_desk.settings_store.store import current_value
from ops_desk.tenancy.scoping import get_in_scope

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class StartedTriage:
    """A session that started. `refusal` says why it must not run, or is "" if it may."""

    session: AgentSession
    request: SessionRequest
    refusal: str = ""


def run_triage(case_id: int) -> bool:
    """Triage the case if it is still `open` and a session slot is free. Return True if it ran.

    A case that is no longer open was triaged already (a retried or duplicate job) or a
    person took it over, so the job skips it. A case with no free slot stays `open` and
    waits; the caller queues waiting cases again when a session ends.
    """
    started = start_triage(case_id)
    if started is None:
        return False
    if started.refusal:
        end = SessionEnd(SessionOutcome(), failure=started.refusal)
    else:
        end = run_session(started.request)
    finish_triage(started.session, end)
    return True


def start_triage(case_id: int) -> StartedTriage | None:
    """Start the session if the case is `open` and a slot is free; otherwise return None."""
    with transaction.atomic():
        case = lock_case(TRIAGE_JOB, case_id)
        if case.state != CaseState.OPEN:
            logger.info(f"Skipped triage of case {case_id}: it is not open")
            return None
        lock_session_slots()
        if free_session_slots() == 0:
            logger.info(f"Triage of case {case_id} waits: every agent session slot is taken")
            return None
        return begin_session(cases_to_cover(case))


def begin_session(covered: list[Case]) -> StartedTriage:
    """Open one session for the covered cases, the first being the one the job is for.

    Every covered case moves to `triaging`. The session's MCP endpoint is the first case's.
    """
    lead = covered[0]
    session, token = open_session(covered)
    identity = AgentSessionIdentity(session)
    for case in covered:
        transition(case, CaseState.TRIAGING, identity)
    point_grouped_cases_at_lead(covered, identity)
    try:
        api_key, refusal = api_key_for(lead.environment), ""
    except AmbiguousApiKeyError as error:
        logger.error(f"Agent session {session.pk} will not run: {error}")
        api_key, refusal = "", str(error)
    request = SessionRequest(
        prompt="\n\n".join(
            filter(None, [triage_prompt(lead, identity), storm_prompt_section(covered)])
        ),
        mcp_url=settings.CORE_INTERNAL_URL + reverse("case-mcp", args=[lead.pk]),
        session_token=token,
        model=session.model,
        token_budget=current_value(lead.environment, "case_token_budget"),
        time_budget_seconds=60 * current_value(lead.environment, "case_time_budget_minutes"),
        api_key=api_key,
    )
    return StartedTriage(session, request, refusal)


def point_grouped_cases_at_lead(covered: list[Case], identity: AgentSessionIdentity) -> None:
    """Comment on each grouped case where this triage's tool calls will appear.

    The session's MCP endpoint is the lead case's, so every tool call lands there (ADR 0021).
    """
    lead = covered[0]
    lead_url = settings.CORE_URL + reverse("case", args=[lead.pk])
    for case in covered[1:]:
        body = (
            f"Storm: one triage covers this case and {len(covered) - 1} others. Its tool calls "
            f"and evidence are on case #{lead.pk}: {lead_url}"
        )
        add_comment(case, identity, body)


def open_session(covered: list[Case]) -> tuple[AgentSession, str]:
    """Create the session and its token, and audit the start on every covered case."""
    lead = covered[0]
    minutes = current_value(lead.environment, "case_time_budget_minutes")
    session, token = AgentSession.start(
        case=lead,
        scopes=TRIAGE_SCOPES,
        model=current_value(lead.environment, "triage_model"),
        expires_at=clock.now() + timedelta(minutes=minutes),
    )
    session.covered_cases.set(covered)
    payload = {
        "agent_session_id": session.pk,
        "model": session.model,
        "scopes": session.scopes,
        "covered_cases": [case.pk for case in covered],
    }
    for case in covered:
        record_on_case(AgentSessionIdentity(session), case, CaseAction.AGENT_SESSION_START, payload)
    return session, token


def run_session(request: SessionRequest) -> SessionEnd:
    """Run the session to its end, or until it goes over its budget."""
    try:
        return run_within_budget(configured.agent_runtime().start(request), request)
    except AgentRuntimeError as error:
        logger.error(f"Agent session for {request.mcp_url} failed to run: {error}")
        return SessionEnd(SessionOutcome(), failure=str(error))


def finish_triage(session: AgentSession, end: SessionEnd) -> bool:
    """Record how the session ended, and move every case it covered to `awaiting-human`.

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
        for case in session.covered_cases.select_related("environment").order_by("pk"):
            record_on_case(AgentSessionIdentity(session), case, CaseAction.TRIAGE_RESULT, payload)
            transition(case, CaseState.AWAITING_HUMAN, AgentSessionIdentity(session))
    return True
