"""The guards a triage passes before its session starts: the concurrency limit and storms.

The core enforces both before a session starts, not in the queue (issue #1). A triage that
finds no free slot leaves its case `open`. When a session ends, the triage job queues every
waiting case again, and a periodic sweep does the same in case that hand-off was lost.
"""

from __future__ import annotations

from django.db import connection
from django.db.models import QuerySet

from ops_desk import clock
from ops_desk.agents.models import AgentSession, SessionState
from ops_desk.cases.models import Case, CaseState
from ops_desk.settings_store.store import current_value
from ops_desk.tenancy.models import Environment


def lock_session_slots(environment: Environment) -> None:
    """Hold this environment's session slots until the transaction ends.

    Two triages that count free slots at the same moment would both see one left. The lock
    makes them count, and start their sessions, one after the other.
    """
    key = f"agent-session-slots:{environment.pk}"
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", [key])


def free_session_slots(environment: Environment) -> int:
    """Sessions that may still start in this environment under the concurrency limit.

    A running session past its `expires_at` does not count: its worker died, and its token
    no longer works, so it holds no slot.
    """
    limit = current_value(environment, "max_concurrent_agent_sessions")
    running = AgentSession.objects.filter(
        environment=environment, state=SessionState.RUNNING, expires_at__gt=clock.now()
    )
    return max(limit - running.count(), 0)


def cases_waiting_for_triage(environment_id: int) -> QuerySet[Case]:
    """Cases still `open` in the environment: each needs a triage that has not started."""
    return Case.objects.filter(environment_id=environment_id, state=CaseState.OPEN)
