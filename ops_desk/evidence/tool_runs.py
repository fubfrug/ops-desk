"""Run one evidence tool for a case: log the call, forward it to the runner, log the result.

The caller has already read the case through the scoping layer, so the identity may read it.
The call is written to the case and the audit log before it is forwarded, so a call that
never returns still shows on the case as `pending`. The redacted output also goes into the
append-only audit log, because the record row can be updated and the audit log cannot.
"""

from __future__ import annotations

from asgiref.sync import sync_to_async
from django.db import transaction
from django.utils import timezone

from ops_desk.audit.log import record
from ops_desk.cases.models import Case
from ops_desk.evidence.models import ToolCallRecord, ToolCallStatus
from ops_desk.runners.connections import RunnerUnavailableError, ToolReply
from ops_desk.runners.tool_calls import connected_runner_id, forward_tool_call
from ops_desk.tenancy.identity import Identity
from runner_protocol.messages import Refusal, ToolCall, ToolError, ToolResult


async def run_tool_on_case(
    identity: Identity, case: Case, tool: str, arguments: dict[str, object]
) -> ToolCallRecord:
    """Return the finished record. Never raises for a refused or failed call."""
    tool_call = await sync_to_async(start_tool_call)(identity, case, tool, arguments)
    status, output = await outcome_of(tool_call)
    return await sync_to_async(finish_tool_call)(tool_call, identity, status, output)


def start_tool_call(
    identity: Identity, case: Case, tool: str, arguments: dict[str, object]
) -> ToolCallRecord:
    with transaction.atomic():
        tool_call = ToolCallRecord.objects.create(
            environment=case.environment,
            case=case,
            tool=tool,
            arguments=arguments,
            runner_id=connected_runner_id(case.environment_id),
            actor_type=identity.actor_type,
            actor_id=identity.actor_id,
        )
        payload = {"tool_call_id": tool_call.pk, "tool": tool, "arguments": arguments}
        audit_on_case(identity, case, "case.tool_call", payload)
    return tool_call


async def outcome_of(tool_call: ToolCallRecord) -> tuple[ToolCallStatus, str]:
    if tool_call.runner_id is None:
        slug = tool_call.case.environment.slug
        return ToolCallStatus.FAILED, f"no runner is connected for environment {slug!r}"
    call = ToolCall(tool=tool_call.tool, arguments=tool_call.arguments)
    try:
        reply = await forward_tool_call(tool_call.runner_id, call)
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
    tool_call: ToolCallRecord, identity: Identity, status: ToolCallStatus, output: str
) -> ToolCallRecord:
    with transaction.atomic():
        tool_call.status = status
        tool_call.output = output
        tool_call.finished_at = timezone.now()
        tool_call.save(update_fields=["status", "output", "finished_at"])
        payload = {
            "tool_call_id": tool_call.pk,
            "tool": tool_call.tool,
            "status": status,
            "runner_id": tool_call.runner_id,
            "output": output,
        }
        audit_on_case(identity, tool_call.case, "case.tool_result", payload)
    return tool_call


def audit_on_case(identity: Identity, case: Case, action: str, payload: dict[str, object]) -> None:
    record(
        actor=identity,
        environment=case.environment,
        action=action,
        target_type="case",
        target_id=str(case.pk),
        payload=payload,
    )
