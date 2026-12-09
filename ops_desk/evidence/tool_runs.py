"""Run one evidence tool for an alert: log the call, forward it to the runner, log the result.

The caller has already read the alert through the scoping layer, so the identity may read it.
The call is written to the alert and the audit log before it is forwarded, so a call that
never returns still shows on the alert as `pending`. The redacted output also goes into the
append-only audit log, because the record row can be updated and the audit log cannot.

If the runner's link drops, the call keeps waiting until its timeout, and the record shows
`timed_out` after that. A reply the runner held across the drop and delivers later still
lands on the record, audited with the runner as the actor (ADR 0017).

A completed `open_runbook_pr` call also records the draft runbook PR on the alert, late or
not, so the alert links the draft as soon as the runner reports the PR (ADR 0020).
"""

from __future__ import annotations

from asgiref.sync import sync_to_async
from django.db import transaction

from ops_desk import clock
from ops_desk.alerts.models import Alert
from ops_desk.audit.log import AlertAction, record_on_alert
from ops_desk.evidence.models import AWAITING_REPLY, ToolCallRecord, ToolCallStatus
from ops_desk.runbooks.drafts import record_opened_draft
from ops_desk.runners.connections import RunnerTimeoutError, RunnerUnavailableError
from ops_desk.runners.identity import RunnerIdentity
from ops_desk.runners.models import Runner
from ops_desk.runners.tool_calls import connected_runner_id, forward_tool_call
from ops_desk.tenancy.identity import Identity
from ops_desk.tenancy.scoping import get_in_scope, scoped
from runner_protocol.messages import (
    Refusal,
    ToolCall,
    ToolError,
    ToolReply,
    ToolResult,
    new_correlation_id,
)
from runner_protocol.tool_names import OPEN_RUNBOOK_PR_TOOL


async def run_tool_on_alert(
    identity: Identity, alert: Alert, tool: str, arguments: dict[str, object]
) -> ToolCallRecord:
    """Return the finished record. Never raises for a refused or failed call."""
    tool_call = await sync_to_async(start_tool_call)(identity, alert, tool, arguments)
    status, output = await outcome_of(tool_call)
    return await sync_to_async(finish_tool_call)(tool_call, identity, status, output)


def start_tool_call(
    identity: Identity, alert: Alert, tool: str, arguments: dict[str, object]
) -> ToolCallRecord:
    with transaction.atomic():
        tool_call = ToolCallRecord.objects.create(
            environment=alert.environment,
            alert=alert,
            tool=tool,
            arguments=arguments,
            correlation_id=new_correlation_id(),
            runner_id=connected_runner_id(identity, alert.environment_id),
            actor_type=identity.actor_type,
            actor_id=identity.actor_id,
        )
        payload = {"tool_call_id": tool_call.pk, "tool": tool, "arguments": arguments}
        record_on_alert(identity, alert, AlertAction.TOOL_CALL, payload)
    return tool_call


async def outcome_of(tool_call: ToolCallRecord) -> tuple[ToolCallStatus, str]:
    if tool_call.runner_id is None:
        slug = tool_call.alert.environment.slug
        return ToolCallStatus.FAILED, f"no runner is connected for environment {slug!r}"
    call = ToolCall(tool_call.tool, tool_call.arguments, tool_call.correlation_id)
    try:
        reply = await forward_tool_call(tool_call.runner_id, call)
    except RunnerTimeoutError as error:
        return ToolCallStatus.TIMED_OUT, str(error)
    except RunnerUnavailableError as error:
        return ToolCallStatus.FAILED, str(error)
    return status_and_text(reply)


def status_and_text(reply: ToolReply) -> tuple[ToolCallStatus, str]:
    match reply:
        case ToolResult(output=output):
            return ToolCallStatus.COMPLETED, output
        case Refusal(reason=reason):
            return ToolCallStatus.REFUSED, reason
        case ToolError(reason=reason):
            return ToolCallStatus.FAILED, reason


def finish_tool_call(
    tool_call: ToolCallRecord,
    identity: Identity,
    status: ToolCallStatus,
    output: str,
    late: bool = False,
) -> ToolCallRecord:
    """Store the outcome and audit it. `late` marks a reply that came after a timeout.

    The record is locked and read again first, because the request's timeout and a late
    runner reply can finish the same call at once. Once a record holds a final outcome, a
    later finish changes nothing and returns the stored record. A late reply may still
    replace a `timed_out` record, but a timeout never replaces a reply.
    """
    with transaction.atomic():
        tool_call = get_in_scope(
            ToolCallRecord.objects.select_for_update().select_related("alert__environment"),
            identity,
            pk=tool_call.pk,
        )
        if tool_call.status not in AWAITING_REPLY:
            return tool_call
        tool_call.status = status
        tool_call.output = output
        tool_call.finished_at = clock.now()
        tool_call.save(update_fields=["status", "output", "finished_at"])
        payload = {
            "tool_call_id": tool_call.pk,
            "tool": tool_call.tool,
            "status": status,
            "runner_id": tool_call.runner_id,
            "output": output,
            "late": late,
        }
        record_on_alert(identity, tool_call.alert, AlertAction.TOOL_RESULT, payload)
        if tool_call.tool == OPEN_RUNBOOK_PR_TOOL and status == ToolCallStatus.COMPLETED:
            record_opened_draft(identity, tool_call.alert, output)
    return tool_call


def record_late_reply(runner: Runner, reply: ToolReply) -> bool:
    """Put a reply that nobody waits for on its tool call record. False if no record awaits it.

    Only a record that this runner was asked for and that still awaits a reply (`pending`, or
    `timed_out`) takes it, so a runner cannot overwrite a finished call or another runner's.
    """
    awaiting = scoped(
        ToolCallRecord.objects.select_related("alert__environment").filter(
            runner=runner, correlation_id=reply.correlation_id, status__in=AWAITING_REPLY
        ),
        RunnerIdentity(runner),
    )
    tool_call = awaiting.first()
    if tool_call is None:
        return False
    status, output = status_and_text(reply)
    finish_tool_call(tool_call, RunnerIdentity(runner), status, output, late=True)
    return True
