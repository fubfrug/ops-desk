"""JSON API for the tool calls on a case. It reads the case through the scoping layer."""

from __future__ import annotations

from django.http import HttpRequest, JsonResponse

from ops_desk.api_view import api_view
from ops_desk.cases.scoped_reads import case_in_scope
from ops_desk.evidence.models import ToolCallRecord
from ops_desk.tenancy.identity import UserIdentity


def tool_call_as_json(tool_call: ToolCallRecord) -> dict[str, object]:
    finished_at = tool_call.finished_at
    return {
        "id": tool_call.pk,
        "tool": tool_call.tool,
        "arguments": tool_call.arguments,
        "status": tool_call.status,
        "output": tool_call.output,
        "runner_id": str(tool_call.runner_id) if tool_call.runner_id else None,
        "actor": {"type": tool_call.actor_type, "id": tool_call.actor_id},
        "requested_at": tool_call.requested_at.isoformat(),
        "finished_at": finished_at.isoformat() if finished_at else None,
    }


@api_view
def case_tool_calls(request: HttpRequest, case_id: int) -> JsonResponse:
    """List the case's tool calls, oldest first."""
    case = case_in_scope(UserIdentity(request.user), case_id)
    tool_calls = case.tool_calls.all()
    return JsonResponse({"tool_calls": [tool_call_as_json(call) for call in tool_calls]})
