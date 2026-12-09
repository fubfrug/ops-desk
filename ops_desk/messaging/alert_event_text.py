"""The text the bot posts for an alert's topic title and for each alert event.

An action this module does not know yet still posts, as the action name and its payload.
An entry that release 0.1.0 wrote as `case.*` posts the same text as its `alert.*` action.

Tool calls post one short line when they finish. Their arguments and output stay on the
alert page, because a phone topic is no place for raw query output.
"""

from __future__ import annotations

import json

from django.contrib.auth import get_user_model

from ops_desk.alerts.models import Alert, AlertSource
from ops_desk.audit.log import AlertAction, alert_action
from ops_desk.audit.models import AuditEntry
from ops_desk.tenancy.identity import ActorType
from ops_desk.tenancy.scoping import within

RUNBOOK_DRAFT_TEXTS = {
    AlertAction.RUNBOOK_DRAFT_OPENED: "Draft runbook (draft, unreviewed)",
    AlertAction.RUNBOOK_DRAFT_MERGED: "Runbook PR merged; the runbook is now",
    AlertAction.RUNBOOK_DRAFT_CLOSED: "Runbook PR closed without merging; the draft was",
    AlertAction.RUNBOOK_LINK_DEAD: "Runbook link is dead; the alert links the existing runbook",
}

# Alert actions that never post. The tool call's result posts instead.
UNPOSTED_ACTIONS = frozenset({AlertAction.TOOL_CALL})


def topic_title(alert: Alert) -> str:
    """`#<alert ID> [<environment>] <alert title>`. The adapter cuts it to its own limit."""
    return f"#{alert.pk} [{alert.environment.slug}] {alert.title}"


def event_text(entry: AuditEntry, alert: Alert) -> str:
    action = alert_action(entry)
    if action == AlertAction.OPEN:
        return opening_text(alert)
    if action == AlertAction.TRANSITION:
        return f"State: {entry.payload['from']} -> {entry.payload['to']} ({actor_label(entry)})"
    if action == AlertAction.COMMENT:
        return f"{actor_label(entry)}: {entry.payload['body']}"
    if action == AlertAction.TOOL_RESULT:
        return f"Tool {entry.payload['tool']}: {entry.payload['status']} ({actor_label(entry)})"
    if action == AlertAction.AGENT_SESSION_START:
        return f"Triage started ({actor_label(entry)}, model {entry.payload['model']})"
    if action == AlertAction.TRIAGE_RESULT:
        return triage_result_text(entry)
    return other_event_text(entry)


def other_event_text(entry: AuditEntry) -> str:
    """A draft runbook event, or else the action name and its payload."""
    lead = RUNBOOK_DRAFT_TEXTS.get(alert_action(entry))
    if lead is not None:
        return f"{lead} at {entry.payload['url']}\nPR: {entry.payload['pull_request_url']}"
    payload = json.dumps(entry.payload, sort_keys=True)
    return f"{alert_action(entry)} ({actor_label(entry)}): {payload}"


def triage_result_text(entry: AuditEntry) -> str:
    """The triage result in full: the operator reads it here instead of on a laptop."""
    result = entry.payload["result"]
    lines = [f"Triage result ({actor_label(entry)})"]
    if result.get("problem"):
        lines.append(f"Problem: {result['problem']}")
    lines += [
        f"Recommendation: {result.get('recommendation') or 'none'}",
        f"Findings: {result.get('findings') or 'none'}",
        f"Confidence: {result.get('confidence') or 'none'}",
        f"Runbook: {result.get('runbook_used') or 'none'}",
        "Evidence:",
    ]
    lines += [f"- {fact}" for fact in result.get("evidence") or ["none"]]
    return "\n".join(lines)


def opening_text(alert: Alert) -> str:
    lines = [
        f"Alert #{alert.pk} opened in {alert.environment.slug}: {alert.title}",
        f"Severity: {alert.severity or 'none'}",
    ]
    if alert.alert_name:
        lines.append(f"Alert: {alert.alert_name} on {alert.host or '?'} ({alert.service or '?'})")
    return "\n".join(lines)


def actor_label(entry: AuditEntry) -> str:
    """A username, an alert source's name, or the actor type and ID."""
    if entry.actor_type == ActorType.USER:
        user = get_user_model().objects.filter(pk=entry.actor_id).first()
        if user is not None:
            return user.get_username()
    if entry.actor_type == ActorType.ALERT_SOURCE:
        source = within(AlertSource.objects.filter(pk=entry.actor_id), entry).first()
        if source is not None:
            return source.name
    return f"{entry.actor_type} {entry.actor_id}"
