"""Storm grouping: when many cases open at once, one triage covers the group (spec, Guards).

More than `storm_case_threshold` cases opening inside `storm_window_seconds` is a storm. A
case's triage is grouped when a storm is under way as the triage starts, or was under way
when the case opened. The second check keeps a case that waited out a long storm in the
group, even after the window has passed. A grouped triage covers every case in the
environment still waiting for triage, and one result goes to each of them.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from ops_desk import clock
from ops_desk.agents.triage_guards import TRIAGE_JOB
from ops_desk.cases.models import Case, CaseState
from ops_desk.settings_store.store import current_value
from ops_desk.tenancy.models import Environment
from ops_desk.tenancy.scoping import scoped


def storm_under_way(environment: Environment, at: datetime) -> bool:
    """True if more than the threshold of cases opened in the window that ends at `at`."""
    window = timedelta(seconds=current_value(environment, "storm_window_seconds"))
    opened = scoped(
        Case.objects.filter(environment=environment, opened_at__gt=at - window, opened_at__lte=at),
        TRIAGE_JOB,
    )
    return opened.count() > current_value(environment, "storm_case_threshold")


def cases_to_cover(case: Case) -> list[Case]:
    """The cases one triage of `case` covers, `case` first, each row locked for update.

    Outside a storm that is `case` alone. In a storm it is every `open` case in the
    environment, oldest first after `case`. Call inside a transaction.
    """
    if not in_storm(case):
        return [case]
    waiting = scoped(
        Case.objects.select_for_update().filter(environment=case.environment, state=CaseState.OPEN),
        TRIAGE_JOB,
    )
    return [case, *waiting.exclude(pk=case.pk).order_by("opened_at", "pk")]


def in_storm(case: Case) -> bool:
    """True if a storm is under way now, or was under way when the case opened."""
    environment = case.environment
    return storm_under_way(environment, clock.now()) or storm_under_way(environment, case.opened_at)


def storm_prompt_section(covered: list[Case]) -> str:
    """The prompt section that lists the other cases in the group, or "" outside a storm."""
    if len(covered) < 2:
        return ""
    lines = [
        "## Storm",
        "",
        f"This triage covers {len(covered)} cases that opened inside a few minutes, because",
        "they are probably one problem. Your one result goes to every case. The other cases:",
        "",
    ]
    lines += [storm_case_line(other) for other in covered[1:]]
    return "\n".join(lines)


def storm_case_line(case: Case) -> str:
    alert = f"{case.alert_name or 'no alert name'} on {case.host or 'no host'}"
    return f"- Case #{case.pk}: {case.title} ({alert}, service {case.service or 'none'})"
