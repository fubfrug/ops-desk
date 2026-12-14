"""A scripted fake agent runtime: it calls the alert's MCP tools and returns a fixed result.

It stands in for headless Claude Code at the agent runtime seam (ADR 0003). Each session
runs a script against the core's MCP endpoint over the Django test client, with the
session token as its bearer token, the way Claude Code would over HTTP.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from django.http import HttpResponse
from django.test import Client

from ops_desk.agents.runtime import SessionOutcome, SessionRequest

DEFAULT_RESULT: dict[str, object] = {
    "evidence": ["promql `up` returned no series"],
    "findings": "The disk on web-1 is filling with old logs.",
    "confidence": "medium",
    "runbook_used": "https://forgejo.example/ops/runbooks/disk-full.md",
    "recommendation": "Rotate the logs on web-1, then watch the disk for an hour.",
}


@dataclass
class AgentContext:
    """What a script sees: the request the core sent, and a way to call MCP methods.

    A script that sets `keeps_running` leaves the session running after the script returns,
    as an agent still at work would, until the core stops it. `tokens_used` is the count the
    session reports while it runs and when it ends.
    """

    request: SessionRequest
    client: Client = field(default_factory=Client)
    tokens_used: int = 1234
    keeps_running: bool = False

    def call(self, method: str, params: dict[str, object] | None = None) -> HttpResponse:
        body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
        return self.post_with_token(self.request.session_token, body)

    def post_with_token(self, token: str, body: dict[str, object]) -> HttpResponse:
        return self.client.post(
            urlsplit(self.request.mcp_url).path,
            data=json.dumps(body),
            content_type="application/json",
            headers={"Authorization": f"Bearer {token}"},
        )


type Script = Callable[[AgentContext], dict[str, object] | None]


def gather_evidence_and_report(agent: AgentContext) -> dict[str, object]:
    """The default script: list the tools, run one PromQL query, and report."""
    agent.call("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}})
    agent.call("tools/list")
    agent.call("tools/call", {"name": "promql", "arguments": {"query": "up"}})
    return DEFAULT_RESULT


@dataclass
class ScriptedSession:
    """One session. The script runs once, the first time the core waits on the session."""

    request: SessionRequest
    script: Script
    agent: AgentContext = field(init=False)
    result: dict[str, object] | None = None
    script_ran: bool = False
    stopped: bool = False

    def __post_init__(self) -> None:
        self.agent = AgentContext(self.request)

    def run_script_once(self) -> None:
        if not self.script_ran:
            self.script_ran = True
            self.result = self.script(self.agent)

    def wait_for_end(self, timeout_seconds: float) -> bool:
        self.run_script_once()
        return not self.agent.keeps_running

    def tokens_so_far(self) -> int:
        return self.agent.tokens_used

    def wait(self) -> SessionOutcome:
        self.run_script_once()
        transcript = json.dumps({"type": "result", "result": self.result})
        return SessionOutcome(self.result, transcript, self.agent.tokens_used)

    def stop(self) -> SessionOutcome:
        """Stop mid-run. The result, if the script gave one, stands in for a partial result."""
        self.stopped = True
        transcript = json.dumps({"type": "assistant", "note": "stopped before the end"})
        return SessionOutcome(self.result, transcript, self.agent.tokens_used)


@dataclass
class ScriptedAgentRuntime:
    """Runs `script` for every session and keeps every request and session it started."""

    script: Script = gather_evidence_and_report
    requests: list[SessionRequest] = field(default_factory=list)
    sessions: list[ScriptedSession] = field(default_factory=list)

    def start(self, request: SessionRequest) -> ScriptedSession:
        self.requests.append(request)
        session = ScriptedSession(request, self.script)
        self.sessions.append(session)
        return session
