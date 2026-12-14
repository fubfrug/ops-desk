"""Watch open draft runbook PRs through the connected runner, and move the link on merge.

The core polls (ADR 0020). While a runner is connected, its connection runs one watch task.
Every `RUNBOOK_POLL_SECONDS` the task asks the runner for the state of each open draft PR in
the runner's environment, with the read-only `forgejo_pr_state` tool. When the runner
reports a merge, the draft is settled and the alert link moves to the base branch. The runner
is the audit actor, because it reported the state.

The task lives on the runner connection because runner connections live only in the core's
web process (ADR 0011), so a job worker could not reach the runner.
"""

from __future__ import annotations

import asyncio
import json
import logging

from ops_desk.runbooks.drafts import open_drafts, settle_draft
from ops_desk.runbooks.models import RunbookDraft
from ops_desk.runners.connections import RunnerUnavailableError
from ops_desk.runners.database_calls import database_call
from ops_desk.runners.identity import RunnerIdentity
from ops_desk.runners.models import Runner
from ops_desk.runners.tool_calls import forward_tool_call
from runner_protocol.messages import ToolCall, ToolResult, new_correlation_id
from runner_protocol.tool_names import PR_STATE_TOOL

logger = logging.getLogger(__name__)

# How often the core asks the runner about open draft PRs. Read at each wait, so tests can
# shorten it. A merge shows on the alert within this long while the runner is connected.
RUNBOOK_POLL_SECONDS = 300.0


async def watch_runbook_drafts(runner: Runner) -> None:
    """Poll forever. The connection cancels this task when it closes."""
    while True:
        await asyncio.sleep(RUNBOOK_POLL_SECONDS)
        # A supervisor loop for the connection's lifetime: one bad poll must not end the
        # watch, so log the traceback and poll again next time.
        try:
            await poll_runbook_drafts(runner)
        except Exception:
            logger.exception(f"Polling draft runbook PRs through runner {runner.pk} failed")


async def poll_runbook_drafts(runner: Runner) -> None:
    for draft in await database_call(open_drafts)(RunnerIdentity(runner)):
        await check_draft(runner, draft)


async def check_draft(runner: Runner, draft: RunbookDraft) -> None:
    arguments = {"repository": draft.repository, "number": draft.pr_number}
    call = ToolCall(PR_STATE_TOOL, arguments, new_correlation_id())
    try:
        reply = await forward_tool_call(runner.pk, call)
    except RunnerUnavailableError as error:
        logger.warning(f"Could not check {draft}: {error}")
        return
    if not isinstance(reply, ToolResult):
        logger.warning(f"Runner {runner.pk} did not report the state of {draft}: {reply.reason}")
        return
    state, merged = reported_state(reply.output)
    await database_call(settle_draft)(RunnerIdentity(runner), draft.pk, state, merged)


def reported_state(output: str) -> tuple[str, bool]:
    """The `state` and `merged` the runner reported. Anything unreadable counts as still open."""
    try:
        reported = json.loads(output)
    except json.JSONDecodeError:
        return "open", False
    if not isinstance(reported, dict):
        return "open", False
    return str(reported.get("state", "open")), reported.get("merged") is True
