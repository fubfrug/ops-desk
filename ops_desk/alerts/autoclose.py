"""Autoclose: resolved alerts close on their own once their autoclose window ends.

The window starts when the alert was resolved and lasts `autoclose_window_days` (a setting).
It is half-open: a firing one second before the end reopens the alert, and at the end the
alert is due to close (ADR 0013). The periodic job in `ops_desk.jobs` calls
`close_expired_alerts`, acting as the `autoclose` system timer.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from django.db import transaction

from ops_desk import clock
from ops_desk.alerts.lifecycle import transition
from ops_desk.alerts.models import Alert, AlertState
from ops_desk.alerts.scoped_reads import alerts_in_scope, lock_alert
from ops_desk.settings_store.store import current_value
from ops_desk.tenancy.identity import SystemTimer

AUTOCLOSE_TIMER = SystemTimer(job="autoclose")


def window_ends_at(alert: Alert) -> datetime:
    """When the resolved `alert` stops being able to reopen."""
    days = current_value(alert.environment, "autoclose_window_days")
    return alert.resolved_at + timedelta(days=days)


def inside_window(alert: Alert) -> bool:
    return clock.now() < window_ends_at(alert)


def close_expired_alerts() -> int:
    """Close every resolved alert whose window has ended, in every environment.

    Returns how many alerts it closed.
    """
    resolved = alerts_in_scope(AUTOCLOSE_TIMER).filter(state=AlertState.RESOLVED)
    return sum(close_if_expired(alert) for alert in resolved)


def close_if_expired(alert: Alert) -> bool:
    """Close the alert if it is still resolved and its window has ended.

    The row lock makes the check and the close one step, so an alert that reopens the alert
    at the same moment either lands first (and the alert stays open) or after the close.
    """
    with transaction.atomic():
        locked = lock_alert(AUTOCLOSE_TIMER, alert.pk)
        if locked.state != AlertState.RESOLVED or inside_window(locked):
            return False
        transition(locked, AlertState.CLOSED, AUTOCLOSE_TIMER)
    return True
