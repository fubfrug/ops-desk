"""The triage prompt: the alert, the case history, linked earlier cases, and the runbook link.

The core never fetches the runbook itself. Reading it may need repository credentials, and
those live only in the runner (ADR 0004). The prompt names the runbook from the alert's
`runbook_url` annotation, and the agent reads it through the evidence tools. When the alert
has no runbook, or a draft replaced its dead link, the prompt names the newest draft runbook
PR for the alert instead, so the agent does not open a second one (ADR 0020).
"""

from __future__ import annotations

import json

from ops_desk.agents.triage_result import RESULT_FIELD_DESCRIPTIONS
from ops_desk.cases.models import Case
from ops_desk.cases.timeline import timeline_for
from ops_desk.runbooks.drafts import runbook_link
from ops_desk.tenancy.identity import Identity

# How far back the prompt follows `earlier_case` links.
MAX_EARLIER_CASES = 3

# Tool output is cut to this many characters in the history, so old queries do not crowd out
# the instructions. The full output stays on the case.
HISTORY_OUTPUT_CHARACTERS = 500

RESULT_INSTRUCTIONS = """\
## What to do

1. Read the runbook named above, if there is one, with the evidence tools.
   If the runbook is "none", write one in Markdown for this alert and open it with the
   `open_runbook_pr` tool, then go on. If you cannot read the runbook because the link is
   dead, do the same: the new draft replaces the dead link on the case. If a draft for this
   alert already exists, the tool opens no second PR and links that draft instead. If a
   draft is named above, open no other PR.
2. Gather evidence with the read-only evidence tools. Change nothing.
3. End with one JSON object as your final message, and no text after it. It has these keys:
""" + "".join(
    f'   - "{name}": {description}\n' for name, description in RESULT_FIELD_DESCRIPTIONS.items()
)


def triage_prompt(case: Case, identity: Identity) -> str:
    """Return the prompt for a triage session on `case`, read as `identity`."""
    sections = [
        f"You are triaging case #{case.pk} in the `{case.environment.slug}` environment.",
        alert_section(case),
        "## Case history\n\n" + history_text(case, identity),
        earlier_cases_section(case, identity),
        RESULT_INSTRUCTIONS,
    ]
    return "\n\n".join(section for section in sections if section)


def alert_section(case: Case) -> str:
    runbook = runbook_line(case)
    lines = [
        "## Alert",
        "",
        f"- Title: {case.title}",
        f"- Alert name: {case.alert_name or 'none'}",
        f"- Host: {case.host or 'none'}",
        f"- Service: {case.service or 'none'}",
        f"- Severity: {case.severity or 'none'}",
        f"- Firings so far: {case.firing_count}",
        f"- Opened: {case.opened_at.isoformat()}",
        f"- Runbook: {runbook}",
    ]
    return "\n".join(lines)


def runbook_line(case: Case) -> str:
    link = runbook_link(case)
    if link is None:
        return "none (the alert has no `runbook_url` annotation)"
    return f"{link['url']} ({link['label']})" if link["label"] else str(link["url"])


def history_text(case: Case, identity: Identity) -> str:
    lines = [history_line(item) for item in timeline_for(case, identity)]
    return "\n".join(lines) or "No history yet."


def history_line(item: dict[str, object]) -> str:
    match item["kind"]:
        case "comment":
            text = f"comment by {item['author']['name']}: {item['body']}"
        case "state_change" if item["from"] is None:
            text = "case opened"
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


def earlier_cases_section(case: Case, identity: Identity) -> str:
    earlier = earlier_cases(case)
    if not earlier:
        return ""
    parts = ["## Earlier cases with the same fingerprint"]
    for linked in earlier:
        heading = f"### Case #{linked.pk}: {linked.title} ({linked.state})"
        parts.append(heading + "\n\n" + history_text(linked, identity))
    return "\n\n".join(parts)


def earlier_cases(case: Case) -> list[Case]:
    """The cases `case` links back to, newest first. A link never leaves the environment."""
    found: list[Case] = []
    linked = case.earlier_case
    while linked is not None and len(found) < MAX_EARLIER_CASES:
        found.append(linked)
        linked = linked.earlier_case
    return found
