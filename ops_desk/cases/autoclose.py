"""Autoclose: resolved cases close on their own once their autoclose window ends.

The window starts when the case was resolved and lasts `autoclose_window_days` (a setting).
It is half-open: a firing one second before the end reopens the case, and at the end the
case is due to close (ADR 0013). The periodic job in `ops_desk.jobs` calls
`close_expired_cases`, acting as the `autoclose` system timer.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from django.db import transaction

from ops_desk import clock
from ops_desk.cases.lifecycle import transition
from ops_desk.cases.models import Case, CaseState
from ops_desk.cases.scoped_reads import cases_in_scope
from ops_desk.settings_store.store import current_value
from ops_desk.tenancy.identity import SystemTimer

AUTOCLOSE_TIMER = SystemTimer(job="autoclose")


def window_ends_at(case: Case) -> datetime:
    """When the resolved `case` stops being able to reopen."""
    days = current_value(case.environment, "autoclose_window_days")
    return case.resolved_at + timedelta(days=days)


def inside_window(case: Case) -> bool:
    return clock.now() < window_ends_at(case)


def close_expired_cases() -> int:
    """Close every resolved case whose window has ended, in every environment.

    Returns how many cases it closed.
    """
    resolved = cases_in_scope(AUTOCLOSE_TIMER).filter(state=CaseState.RESOLVED)
    return sum(close_if_expired(case) for case in resolved)


def close_if_expired(case: Case) -> bool:
    """Close the case if it is still resolved and its window has ended.

    The row lock makes the check and the close one step, so an alert that reopens the case
    at the same moment either lands first (and the case stays open) or after the close.
    """
    with transaction.atomic():
        locked = Case.objects.select_for_update().select_related("environment").get(pk=case.pk)
        if locked.state != CaseState.RESOLVED or inside_window(locked):
            return False
        transition(locked, CaseState.CLOSED, AUTOCLOSE_TIMER)
    return True
