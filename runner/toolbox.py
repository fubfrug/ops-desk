"""Answer the core's tool calls: check the local policy, run the tool, redact the output.

Every reply that leaves the runner passes through the redactor here, including refusal and
error reasons, because a backend error can quote a URL or a header (ADR 0004).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path

from runner.evidence_backends import EvidenceBackendError, HttpPrometheus, PrometheusBackend
from runner.forgejo_backend import ForgejoBackend, HttpForgejo
from runner.forgejo_tool import FORGEJO_CREDENTIAL, forgejo_request, readable_contents
from runner.held_credentials import HeldCredential, load_held_credentials, secret_values
from runner.policy import Policy, PolicyRefusalError, load_policy
from runner.promql_tool import PROMETHEUS_CREDENTIAL, promql_request
from runner.redaction import Redactor
from runner.runbook_pr_backend import GitRunbookPullRequests, RunbookPullRequests
from runner.runbook_pr_tool import (
    RUNBOOK_PR_CREDENTIAL,
    opened_pull_request_text,
    pull_request_state_request,
    pull_request_state_text,
    runbook_draft,
)
from runner.ssh_backend import OpenSshClient, SshBackend
from runner.ssh_tool import SSH_CREDENTIAL, ssh_request
from runner.tool_arguments import ToolArgumentError
from runner_protocol.messages import Refusal, ToolCall, ToolError, ToolResult
from runner_protocol.tool_names import (
    FORGEJO_READ_TOOL,
    OPEN_RUNBOOK_PR_TOOL,
    PR_STATE_TOOL,
    PROMQL_TOOL,
    SSH_TOOL,
)

logger = logging.getLogger(__name__)

# Output past this many characters is cut, after redaction, so one query cannot flood the
# agent's context or the case record.
MAX_OUTPUT_CHARACTERS = 200_000

type ToolReply = ToolResult | ToolError | Refusal


@dataclass(frozen=True)
class Toolbox:
    """The runner's policy, held credentials, redactor, and tool backends."""

    policy: Policy = field(default_factory=Policy)
    credentials: dict[str, HeldCredential] = field(default_factory=dict)
    redactor: Redactor = field(default_factory=Redactor)
    prometheus: PrometheusBackend = field(default_factory=HttpPrometheus)
    ssh: SshBackend = field(default_factory=OpenSshClient)
    forgejo: ForgejoBackend = field(default_factory=HttpForgejo)
    pull_requests: RunbookPullRequests = field(default_factory=GitRunbookPullRequests)

    async def answer(self, call: ToolCall) -> ToolReply:
        """Return the reply for one call. Never raises for a refused or failed call."""
        try:
            output = await self.run(call)
        except PolicyRefusalError as refusal:
            reason = self.redactor.redact(str(refusal))
            logger.warning(f"Refused tool call {call.correlation_id} ({call.tool}): {reason}")
            return Refusal(reason, correlation_id=call.correlation_id)
        except (ToolArgumentError, EvidenceBackendError) as error:
            reason = self.redactor.redact(str(error))
            logger.warning(f"Tool call {call.correlation_id} ({call.tool}) failed: {reason}")
            return ToolError(reason, correlation_id=call.correlation_id)
        logger.info(f"Answered tool call {call.correlation_id} ({call.tool})")
        return ToolResult(truncated(self.redactor.redact(output)), call.correlation_id)

    async def run(self, call: ToolCall) -> str:
        self.policy.check_tool(call.tool)
        tools: dict[str, Callable[[dict[str, object]], Awaitable[str]]] = {
            PROMQL_TOOL: self.run_promql,
            SSH_TOOL: self.run_ssh,
            FORGEJO_READ_TOOL: self.run_forgejo,
            OPEN_RUNBOOK_PR_TOOL: self.run_open_runbook_pr,
            PR_STATE_TOOL: self.run_pr_state,
        }
        tool = tools.get(call.tool)
        if tool is None:
            raise ToolArgumentError(f"this runner has no tool {call.tool!r}")
        return await tool(call.arguments)

    async def run_promql(self, arguments: dict[str, object]) -> str:
        credential = self.credential(PROMETHEUS_CREDENTIAL)
        request = promql_request(arguments, credential)
        self.policy.check_endpoint(credential.name, request.endpoint)
        return await asyncio.to_thread(self.prometheus.query, request)

    async def run_ssh(self, arguments: dict[str, object]) -> str:
        request = ssh_request(arguments, self.credential(SSH_CREDENTIAL))
        self.policy.check_host(SSH_CREDENTIAL, request.host)
        return await asyncio.to_thread(self.ssh.run, request)

    async def run_forgejo(self, arguments: dict[str, object]) -> str:
        credential = self.credential(FORGEJO_CREDENTIAL)
        request = forgejo_request(arguments, credential)
        self.policy.check_endpoint(credential.name, request.endpoint)
        return readable_contents(await asyncio.to_thread(self.forgejo.contents, request))

    async def run_open_runbook_pr(self, arguments: dict[str, object]) -> str:
        credential = self.credential(RUNBOOK_PR_CREDENTIAL)
        draft = runbook_draft(arguments, credential)
        self.policy.check_endpoint(credential.name, draft.endpoint)
        self.policy.check_repository(credential.name, f"{draft.owner}/{draft.repository}")
        opened = await asyncio.to_thread(self.pull_requests.open_pull_request, draft)
        return opened_pull_request_text(draft, opened)

    async def run_pr_state(self, arguments: dict[str, object]) -> str:
        credential = self.credential(FORGEJO_CREDENTIAL)
        request = pull_request_state_request(arguments, credential)
        self.policy.check_endpoint(credential.name, request.endpoint)
        return pull_request_state_text(await asyncio.to_thread(self.forgejo.pull_request, request))

    def credential(self, name: str) -> HeldCredential:
        held = self.credentials.get(name)
        if held is None:
            raise EvidenceBackendError(f"this runner holds no {name!r} credential")
        return held


def truncated(output: str) -> str:
    if len(output) <= MAX_OUTPUT_CHARACTERS:
        return output
    removed = len(output) - MAX_OUTPUT_CHARACTERS
    return f"{output[:MAX_OUTPUT_CHARACTERS]}\n[TRUNCATED: {removed} characters removed]"


def load_toolbox(
    policy_file: Path,
    credentials_file: Path,
    prometheus: PrometheusBackend | None = None,
    ssh: SshBackend | None = None,
    forgejo: ForgejoBackend | None = None,
    pull_requests: RunbookPullRequests | None = None,
) -> Toolbox:
    """Build the toolbox from the policy file and the held credentials file.

    Pass a backend only to replace the real one, as tests do.

    Raises:
        PolicyFileError: the policy file is malformed.
        HeldCredentialsFileError: the credentials file is malformed.
    """
    credentials = load_held_credentials(credentials_file)
    return Toolbox(
        policy=load_policy(policy_file),
        credentials=credentials,
        redactor=Redactor.holding(secret_values(credentials)),
        prometheus=prometheus or HttpPrometheus(),
        ssh=ssh or OpenSshClient(),
        forgejo=forgejo or HttpForgejo(),
        pull_requests=pull_requests or GitRunbookPullRequests(),
    )
