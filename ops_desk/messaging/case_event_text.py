"""The text the bot posts for a case's topic title and for each case event.

An action this module does not know yet still posts, as the action name and its payload.

Tool calls post one short line when they finish. Their arguments and output stay on the
case page, because a phone topic is no place for raw query output.
"""

from __future__ import annotations

import json

from django.contrib.auth import get_user_model

from ops_desk.alerts.models import AlertSource
from ops_desk.audit.log import CaseAction
from ops_desk.audit.models import AuditEntry
from ops_desk.cases.models import Case
from ops_desk.tenancy.identity import ActorType
from ops_desk.tenancy.scoping import within

RUNBOOK_DRAFT_TEXTS = {
    CaseAction.RUNBOOK_DRAFT_OPENED: "Draft runbook (draft, unreviewed)",
    CaseAction.RUNBOOK_DRAFT_MERGED: "Runbook PR merged; the runbook is now",
    CaseAction.RUNBOOK_DRAFT_CLOSED: "Runbook PR closed without merging; the draft was",
    CaseAction.RUNBOOK_LINK_DEAD: "Runbook link is dead; the case links the existing runbook",
}

# Case actions that never post. The tool call's result posts instead.
UNPOSTED_ACTIONS = frozenset({CaseAction.TOOL_CALL})


def topic_title(case: Case) -> str:
    """`#<case ID> [<environment>] <case title>`. The adapter cuts it to its own limit."""
    return f"#{case.pk} [{case.environment.slug}] {case.title}"


def event_text(entry: AuditEntry, case: Case) -> str:
    if entry.action == CaseAction.OPEN:
        return opening_text(case)
    if entry.action == CaseAction.TRANSITION:
        return f"State: {entry.payload['from']} -> {entry.payload['to']} ({actor_label(entry)})"
    if entry.action == CaseAction.COMMENT:
        return f"{actor_label(entry)}: {entry.payload['body']}"
    if entry.action == CaseAction.TOOL_RESULT:
        return f"Tool {entry.payload['tool']}: {entry.payload['status']} ({actor_label(entry)})"
    if entry.action == CaseAction.AGENT_SESSION_START:
        return f"Triage started ({actor_label(entry)}, model {entry.payload['model']})"
    if entry.action == CaseAction.TRIAGE_RESULT:
        return triage_result_text(entry)
    return other_event_text(entry)


def other_event_text(entry: AuditEntry) -> str:
    """A draft runbook event, or else the action name and its payload."""
    lead = RUNBOOK_DRAFT_TEXTS.get(entry.action)
    if lead is not None:
        return f"{lead} at {entry.payload['url']}\nPR: {entry.payload['pull_request_url']}"
    return f"{entry.action} ({actor_label(entry)}): {json.dumps(entry.payload, sort_keys=True)}"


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
        source = within(AlertSource.objects.filter(pk=entry.actor_id), entry).first()
        if source is not None:
            return source.name
    return f"{entry.actor_type} {entry.actor_id}"
