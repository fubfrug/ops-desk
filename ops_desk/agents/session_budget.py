"""The per-case budget: watch a running session and stop it when it goes over.

The core enforces the budget itself, not the queue and not the runtime (ADR 0006). It checks
the session's token count and the time on the core's clock every few seconds. An overrun
stops the session, and `stop()` returns what the agent left so far.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from ops_desk import clock
from ops_desk.agents.runtime import RunningSession, SessionOutcome, SessionRequest

logger = logging.getLogger(__name__)

CHECK_INTERVAL_SECONDS = 5

# Every overrun note starts with this, so the case page and the result show it plainly.
BUDGET_EXCEEDED = "budget exceeded"


@dataclass(frozen=True)
class BudgetedRun:
    """A session's outcome, and why the core stopped it (empty if it ended on its own)."""

    outcome: SessionOutcome
    overrun: str


def run_within_budget(running: RunningSession, request: SessionRequest) -> BudgetedRun:
    """Wait for the session to end, and stop it first if it goes over its budget."""
    deadline = clock.now() + timedelta(seconds=request.time_budget_seconds)
    while not running.wait_for_end(CHECK_INTERVAL_SECONDS):
        overrun = budget_overrun(running, request, deadline)
        if overrun:
            logger.warning(f"Stopping the agent session for {request.mcp_url}: {overrun}")
            return BudgetedRun(running.stop(), overrun)
    return BudgetedRun(running.wait(), "")


def budget_overrun(running: RunningSession, request: SessionRequest, deadline: datetime) -> str:
    """Say how the session went over its budget, or return an empty string if it has not."""
    tokens = running.tokens_so_far()
    if tokens > request.token_budget:
        return f"{BUDGET_EXCEEDED}: the session used {tokens} of its {request.token_budget} tokens"
    if clock.now() >= deadline:
        minutes = request.time_budget_seconds // 60
        return f"{BUDGET_EXCEEDED}: the session ran past its {minutes} minutes"
    return ""
