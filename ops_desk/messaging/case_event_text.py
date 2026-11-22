"""The text the bot posts for a case's topic title and for each case event.

An action this module does not know yet (a triage result, before its own text exists) still
posts, as the action name and its payload.

Tool calls post one short line when they finish. Their arguments and output stay on the
case page, because a phone topic is no place for raw query output.
"""

from __future__ import annotations

import json

from django.contrib.auth import get_user_model

from ops_desk.alerts.models import AlertSource
from ops_desk.audit.models import AuditEntry
from ops_desk.cases.models import Case
from ops_desk.tenancy.identity import ActorType

# Case actions that never post. The tool call's result posts instead.
UNPOSTED_ACTIONS = frozenset({"case.tool_call"})


def topic_title(case: Case) -> str:
    """`#<case ID> [<environment>] <case title>`. The adapter cuts it to its own limit."""
    return f"#{case.pk} [{case.environment.slug}] {case.title}"


def event_text(entry: AuditEntry, case: Case) -> str:
    if entry.action == "case.open":
        return opening_text(case)
    if entry.action == "case.transition":
        return f"State: {entry.payload['from']} -> {entry.payload['to']} ({actor_label(entry)})"
    if entry.action == "case.comment":
        return f"{actor_label(entry)}: {entry.payload['body']}"
    if entry.action == "case.tool_result":
        return f"Tool {entry.payload['tool']}: {entry.payload['status']} ({actor_label(entry)})"
    return f"{entry.action} ({actor_label(entry)}): {json.dumps(entry.payload, sort_keys=True)}"


def opening_text(case: Case) -> str:
    lines = [
        f"Case #{case.pk} opened in {case.environment.slug}: {case.title}",
        f"Severity: {case.severity or 'none'}",
    ]
    if case.alert_name:
        lines.append(f"Alert: {case.alert_name} on {case.host or '?'} ({case.service or '?'})")
    return "\n".join(lines)


def actor_label(entry: AuditEntry) -> str:
    """A username, an alert source's name, or the actor type and ID."""
    if entry.actor_type == ActorType.USER:
        user = get_user_model().objects.filter(pk=entry.actor_id).first()
        if user is not None:
            return user.get_username()
    if entry.actor_type == ActorType.ALERT_SOURCE:
        source = AlertSource.objects.filter(pk=entry.actor_id).first()
        if source is not None:
            return source.name
    return f"{entry.actor_type} {entry.actor_id}"
