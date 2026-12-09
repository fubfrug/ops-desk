"""A late runner reply and the waiting request's timeout race to finish the same tool call.

The request thread can stall after its 60-second wait ends but before it saves the timeout.
If the runner reconnects in that gap, its held reply lands first. The stale timeout must
not replace the delivered evidence (ADR 0017).
"""

from __future__ import annotations

from django.contrib.auth.models import User
from django.test import Client
from mcp_scenarios import tool_calls_on_alert

from ops_desk.alerts.models import Alert
from ops_desk.evidence.models import ToolCallRecord, ToolCallStatus
from ops_desk.evidence.tool_runs import finish_tool_call, record_late_reply, start_tool_call
from ops_desk.runners.models import Runner
from ops_desk.tenancy.identity import UserIdentity
from runner.credentials import RunnerCredentials
from runner_protocol.messages import ToolResult


def test_a_stale_timeout_does_not_replace_a_reply_that_landed_first(
    client: Client,
    staging_user: User,
    staging_alert: Alert,
    staging_runner: RunnerCredentials,
) -> None:
    identity = UserIdentity(staging_user)
    tool_call = start_tool_call(identity, staging_alert, "ssh", {"host": "web-1"})
    runner = Runner.objects.get(pk=staging_runner.runner_id)
    # The runner was connected when the call went out.
    ToolCallRecord.objects.filter(pk=tool_call.pk).update(runner=runner)
    tool_call.runner_id = runner.pk

    reply = ToolResult("up 3 days", correlation_id=tool_call.correlation_id)
    assert record_late_reply(runner, reply)
    finish_tool_call(tool_call, identity, ToolCallStatus.TIMED_OUT, "no reply within 60 s")

    logged = tool_calls_on_alert(client, staging_user, staging_alert)
    assert [(item["status"], item["output"]) for item in logged] == [("completed", "up 3 days")]
