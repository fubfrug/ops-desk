"""An alert's timeline: comments, state changes, tool calls, and triage results, oldest first.

Comments come from the ticket store. State changes and triage results come from the audit
log, which the core keeps and the ticket store never sees. Tool calls come from the alert's
tool call records.
The JSON API and the alert page show the same items.

Entries that release 0.1.0 wrote as `case.*` actions on target type `case` show beside the
`alert.*` entries written since (ADR 0024).
"""

from __future__ import annotations

from datetime import datetime

from ops_desk.alerts.models import Alert, AlertState
from ops_desk.audit.log import (
    ALERT_TARGETS,
    AlertAction,
    both_spellings,
    current_action,
    entries_in_scope,
)
from ops_desk.audit.models import AuditEntry
from ops_desk.evidence.models import ToolCallRecord
from ops_desk.tenancy.identity import Identity
from ops_desk.tickets.configured import ticket_store
from ops_desk.tickets.seam import TicketComment

STATE_ACTIONS = (AlertAction.OPEN, AlertAction.TRANSITION)
TRIAGE_RESULT_ACTION = AlertAction.TRIAGE_RESULT


def timeline_for(alert: Alert, identity: Identity) -> list[dict[str, object]]:
    """Every item on the alert's timeline, as JSON-ready dicts, oldest first.

    A comment is `{"kind": "comment", "at", "author": {"type", "name"}, "body"}`.
    A state change is `{"kind": "state_change", "at", "actor": {"type", "id"}, "from", "to"}`;
    the alert opening is a state change from None to `open`.
    A tool call is `{"kind": "tool_call", "at", "actor", "tool", "arguments", "status",
    "output"}`; `output` is the runner's redacted result, or the reason it was refused or
    failed.
    A triage result is `{"kind": "triage_result", "at", "actor", "result"}`; `result` holds
    `evidence`, `findings`, `confidence`, `runbook_used`, `recommendation`, and `problem`
    when the agent gave no usable result.
    """
    comments = [comment_item(comment) for comment in ticket_store().comments(alert)]
    entries = entries_in_scope(identity).filter(
        target_type__in=ALERT_TARGETS,
        target_id=str(alert.pk),
        action__in=both_spellings((*STATE_ACTIONS, TRIAGE_RESULT_ACTION)),
    )
    changes = [audit_item(entry) for entry in entries]
    tool_calls = [tool_call_item(tool_call) for tool_call in alert.tool_calls.all()]
    return sorted(
        changes + comments + tool_calls, key=lambda item: datetime.fromisoformat(item["at"])
    )


def comment_item(comment: TicketComment) -> dict[str, object]:
    return {
        "kind": "comment",
        "at": comment.at.isoformat(),
        "author": {"type": comment.author_type, "name": comment.author_name},
        "body": comment.body,
    }


def audit_item(entry: AuditEntry) -> dict[str, object]:
    if current_action(entry.action) == TRIAGE_RESULT_ACTION:
        return triage_result_item(entry)
    return state_change_item(entry)


def triage_result_item(entry: AuditEntry) -> dict[str, object]:
    return {
        "kind": "triage_result",
        "at": entry.at.isoformat(),
        "actor": {"type": entry.actor_type, "id": entry.actor_id},
        "result": entry.payload["result"],
    }


def state_change_item(entry: AuditEntry) -> dict[str, object]:
    opened = current_action(entry.action) == AlertAction.OPEN
    return {
        "kind": "state_change",
        "at": entry.at.isoformat(),
        "actor": {"type": entry.actor_type, "id": entry.actor_id},
        "from": None if opened else entry.payload["from"],
        "to": AlertState.OPEN.value if opened else entry.payload["to"],
    }


def tool_call_item(tool_call: ToolCallRecord) -> dict[str, object]:
    return {
        "kind": "tool_call",
        "at": tool_call.requested_at.isoformat(),
        "actor": {"type": tool_call.actor_type, "id": tool_call.actor_id},
        "tool": tool_call.tool,
        "arguments": tool_call.arguments,
        "status": tool_call.status,
        "output": tool_call.output,
    }
