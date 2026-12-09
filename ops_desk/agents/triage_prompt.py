"""The triage prompt: the alert, the alert history, linked earlier alerts, and the runbook link.

The core never fetches the runbook itself. Reading it may need repository credentials, and
those live only in the runner (ADR 0004). The prompt names the runbook from the alert's
`runbook_url` annotation, and the agent reads it through the evidence tools. When the alert
has no runbook, or a draft replaced its dead link, the prompt names the newest draft runbook
PR for the alert instead, so the agent does not open a second one (ADR 0020).
"""

from __future__ import annotations

import json

from ops_desk.agents.triage_result import RESULT_FIELD_DESCRIPTIONS
from ops_desk.alerts.models import Alert
from ops_desk.alerts.timeline import timeline_for
from ops_desk.runbooks.drafts import runbook_link
from ops_desk.tenancy.identity import Identity

# How far back the prompt follows `earlier_alert` links.
MAX_EARLIER_ALERTS = 3

# Tool output is cut to this many characters in the history, so old queries do not crowd out
# the instructions. The full output stays on the alert.
HISTORY_OUTPUT_CHARACTERS = 500

RESULT_INSTRUCTIONS = """\
## What to do

1. Read the runbook named above, if there is one, with the evidence tools.
   If the runbook is "none", write one in Markdown for this alert and open it with the
   `open_runbook_pr` tool, then go on. If you cannot read the runbook because the link is
   dead, do the same: the new draft replaces the dead link on the alert. If a draft for this
   alert already exists, the tool opens no second PR and links that draft instead. If a
   draft is named above, open no other PR.
2. Gather evidence with the read-only evidence tools. Change nothing.
3. End with one JSON object as your final message, and no text after it. It has these keys:
""" + "".join(
    f'   - "{name}": {description}\n' for name, description in RESULT_FIELD_DESCRIPTIONS.items()
)


def triage_prompt(alert: Alert, identity: Identity) -> str:
    """Return the prompt for a triage session on `alert`, read as `identity`."""
    sections = [
        f"You are triaging alert #{alert.pk} in the `{alert.environment.slug}` environment.",
        alert_section(alert),
        "## Alert history\n\n" + history_text(alert, identity),
        earlier_alerts_section(alert, identity),
        RESULT_INSTRUCTIONS,
    ]
    return "\n\n".join(section for section in sections if section)


def alert_section(alert: Alert) -> str:
    runbook = runbook_line(alert)
    lines = [
        "## Alert",
        "",
        f"- Title: {alert.title}",
        f"- Alert name: {alert.alert_name or 'none'}",
        f"- Host: {alert.host or 'none'}",
        f"- Service: {alert.service or 'none'}",
        f"- Severity: {alert.severity or 'none'}",
        f"- Firings so far: {alert.firing_count}",
        f"- Opened: {alert.opened_at.isoformat()}",
        f"- Runbook: {runbook}",
    ]
    return "\n".join(lines)


def runbook_line(alert: Alert) -> str:
    link = runbook_link(alert)
    if link is None:
        return "none (the alert has no `runbook_url` annotation)"
    return f"{link['url']} ({link['label']})" if link["label"] else str(link["url"])


def history_text(alert: Alert, identity: Identity) -> str:
    lines = [history_line(item) for item in timeline_for(alert, identity)]
    return "\n".join(lines) or "No history yet."


def history_line(item: dict[str, object]) -> str:
    match item["kind"]:
        case "comment":
            text = f"comment by {item['author']['name']}: {item['body']}"
        case "state_change" if item["from"] is None:
            text = "alert opened"
        case "state_change":
            text = f"state {item['from']} -> {item['to']}"
        case "tool_call":
            output = str(item["output"])[:HISTORY_OUTPUT_CHARACTERS]
            arguments = json.dumps(item["arguments"], sort_keys=True)
            text = f"tool {item['tool']} {arguments} ({item['status']}): {output}"
        case "triage_result":
            text = f"triage result: {json.dumps(item['result'], sort_keys=True)}"
        case _:
            text = str(item["kind"])
    return f"- {item['at']} {text}"


def earlier_alerts_section(alert: Alert, identity: Identity) -> str:
    earlier = earlier_alerts(alert)
    if not earlier:
        return ""
    parts = ["## Earlier alerts with the same fingerprint"]
    for linked in earlier:
        heading = f"### Alert #{linked.pk}: {linked.title} ({linked.state})"
        parts.append(heading + "\n\n" + history_text(linked, identity))
    return "\n\n".join(parts)


def earlier_alerts(alert: Alert) -> list[Alert]:
    """The alerts `alert` links back to, newest first. A link never leaves the environment."""
    found: list[Alert] = []
    linked = alert.earlier_alert
    while linked is not None and len(found) < MAX_EARLIER_ALERTS:
        found.append(linked)
        linked = linked.earlier_alert
    return found
