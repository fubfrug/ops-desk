"""The guards a triage passes before its session starts: the concurrency limit and storms.

The core enforces both before a session starts, not in the queue (issue #1). A triage that
finds no free slot leaves its case `open`. When a session ends, the triage job queues every
waiting case again, and a periodic sweep does the same in case that hand-off was lost.
"""

from __future__ import annotations

from django.db.models import QuerySet

from ops_desk import clock
from ops_desk.agents.models import AgentSession, SessionState
from ops_desk.cases.models import Case, CaseState
from ops_desk.database_locks import hold_transaction_lock
from ops_desk.settings_store.store import current_value
from ops_desk.tenancy.identity import SystemTimer
from ops_desk.tenancy.models import Environment
from ops_desk.tenancy.scoping import scoped

# Triage runs as a queued job, so it reads cases and sessions as this system identity.
TRIAGE_JOB = SystemTimer(job="triage")


def lock_session_slots() -> None:
    """Hold the deployment's session slots until the transaction ends.

    Two triages that count free slots at the same moment would both see one left. The lock
    makes them count, and start their sessions, one after the other, in every environment.
    """
    hold_transaction_lock("agent-session-slots")


def free_session_slots(environment: Environment) -> int:
    """Sessions that may still start under the concurrency limit, for a case in `environment`.

    The limit caps running sessions in the whole deployment (issue #12), so every
    environment's sessions count. The limit itself is `environment`'s setting, so a smaller
    value in one environment holds that environment's triages back sooner (ADR 0021).

    A running session past its `expires_at` does not count: its worker died, and its token
    no longer works, so it holds no slot.
    """
    limit = current_value(environment, "max_concurrent_agent_sessions")
    running = scoped(
        AgentSession.objects.filter(state=SessionState.RUNNING, expires_at__gt=clock.now()),
        TRIAGE_JOB,
    )
    return max(limit - running.count(), 0)


def cases_waiting_for_triage(environment_id: int) -> QuerySet[Case]:
    """Cases still `open` in the environment: each needs a triage that has not started."""
    return scoped(
        Case.objects.filter(environment_id=environment_id, state=CaseState.OPEN), TRIAGE_JOB
    )
