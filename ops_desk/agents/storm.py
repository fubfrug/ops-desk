"""Storm grouping: when many alerts open at once, one triage covers the group (spec, Guards).

More than `storm_alert_threshold` alerts opening inside `storm_window_seconds` is a storm. An
alert's triage is grouped when a storm is under way as the triage starts, or was under way
when the alert opened. The second check keeps an alert that waited out a long storm in the
group, even after the window has passed. A grouped triage covers every alert in the
environment still waiting for triage, and one result goes to each of them.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from ops_desk import clock
from ops_desk.agents.triage_guards import TRIAGE_JOB
from ops_desk.alerts.models import Alert, AlertState
from ops_desk.settings_store.store import current_value
from ops_desk.tenancy.models import Environment
from ops_desk.tenancy.scoping import scoped


def storm_under_way(environment: Environment, at: datetime) -> bool:
    """True if more than the threshold of alerts opened in the window that ends at `at`."""
    window = timedelta(seconds=current_value(environment, "storm_window_seconds"))
    opened = scoped(
        Alert.objects.filter(environment=environment, opened_at__gt=at - window, opened_at__lte=at),
        TRIAGE_JOB,
    )
    return opened.count() > current_value(environment, "storm_alert_threshold")


def alerts_to_cover(alert: Alert) -> list[Alert]:
    """The alerts one triage of `alert` covers, `alert` first, each row locked for update.

    Outside a storm that is `alert` alone. In a storm it is every `open` alert in the
    environment, oldest first after `alert`. Call inside a transaction.
    """
    if not in_storm(alert):
        return [alert]
    waiting = scoped(
        Alert.objects.select_for_update().filter(
            environment=alert.environment, state=AlertState.OPEN
        ),
        TRIAGE_JOB,
    )
    return [alert, *waiting.exclude(pk=alert.pk).order_by("opened_at", "pk")]


def in_storm(alert: Alert) -> bool:
    """True if a storm is under way now, or was under way when the alert opened."""
    environment = alert.environment
    return storm_under_way(environment, clock.now()) or storm_under_way(
        environment, alert.opened_at
    )


def storm_prompt_section(covered: list[Alert]) -> str:
    """The prompt section that lists the other alerts in the group, or "" outside a storm."""
    if len(covered) < 2:
        return ""
    lines = [
        "## Storm",
        "",
        f"This triage covers {len(covered)} alerts that opened inside a few minutes, because",
        "they are probably one problem. Your one result goes to every alert. The other alerts:",
        "",
    ]
    lines += [storm_alert_line(other) for other in covered[1:]]
    return "\n".join(lines)


def storm_alert_line(alert: Alert) -> str:
    source = f"{alert.alert_name or 'no alert name'} on {alert.host or 'no host'}"
    return f"- Alert #{alert.pk}: {alert.title} ({source}, service {alert.service or 'none'})"
