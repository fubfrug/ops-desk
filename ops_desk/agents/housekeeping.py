"""Agent session housekeeping: purge old transcripts, and end sessions whose job died.

Periodic jobs in `ops_desk.jobs` call these functions. Each acts as a system timer, so its
writes reach the audit log with that timer as the actor.
"""

from __future__ import annotations

import logging
from datetime import timedelta

from django.db import transaction

from ops_desk import clock
from ops_desk.agents.models import AgentSession, SessionState
from ops_desk.agents.runtime import SessionOutcome
from ops_desk.agents.session_budget import SessionEnd
from ops_desk.agents.triage import finish_triage
from ops_desk.audit.log import record
from ops_desk.settings_store.store import current_value
from ops_desk.tenancy.identity import SystemTimer
from ops_desk.tenancy.models import Environment
from ops_desk.tenancy.scoping import readable_environments, scoped

logger = logging.getLogger(__name__)

TRANSCRIPT_PURGE_TIMER = SystemTimer(job="transcript_purge")
LOST_SESSION_SWEEP = SystemTimer(job="lost_session_sweep")

# How long past `expires_at` a running session may stay before the sweep calls it lost. The
# budget check stops a live session at its time budget, which is when `expires_at` falls, so
# a session still running well after that has no job watching it.
LOST_SESSION_GRACE = timedelta(minutes=5)

LOST_SESSION_FAILURE = "its triage job stopped before the session ended, so the session was lost"


def purge_old_transcripts() -> int:
    """Empty the transcripts of sessions that ended before each environment's retention.

    Only the transcript goes. The session row, its result, the alert, and the audit log stay
    (spec, Retention). Returns how many transcripts it emptied.
    """
    environments = readable_environments(TRANSCRIPT_PURGE_TIMER)
    return sum(purge_environment_transcripts(environment) for environment in environments)


def purge_environment_transcripts(environment: Environment) -> int:
    days = current_value(environment, "transcript_retention_days")
    expired = scoped(
        AgentSession.objects.filter(
            environment=environment, ended_at__lt=clock.now() - timedelta(days=days)
        ).exclude(transcript=""),
        TRANSCRIPT_PURGE_TIMER,
    )
    with transaction.atomic():
        session_ids = list(expired.values_list("pk", flat=True))
        if not session_ids:
            return 0
        AgentSession.objects.filter(pk__in=session_ids).update(transcript="")
        record(
            actor=TRANSCRIPT_PURGE_TIMER,
            environment=environment,
            action="agent_session.transcripts_purged",
            target_type="environment",
            target_id=environment.slug,
            payload={"agent_session_ids": session_ids, "retention_days": days},
        )
    logger.info("Purged %s agent transcripts in %s", len(session_ids), environment.slug)
    return len(session_ids)


def end_lost_sessions() -> int:
    """End every running session well past `expires_at`, and hand its alerts to a person.

    Returns how many sessions it ended.
    """
    lost = scoped(
        AgentSession.objects.filter(
            state=SessionState.RUNNING, expires_at__lt=clock.now() - LOST_SESSION_GRACE
        ),
        LOST_SESSION_SWEEP,
    )
    ended = 0
    for session in lost.select_related("environment"):
        logger.warning(f"Ending lost agent session {session.pk} on alert {session.alert_id}")
        ended += finish_triage(session, SessionEnd(SessionOutcome(), failure=LOST_SESSION_FAILURE))
    return ended
