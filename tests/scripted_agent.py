"""A scripted fake agent runtime: it calls the case's MCP tools and returns a fixed result.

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
    """What a script sees: the request the core sent, and a way to call MCP methods."""

    request: SessionRequest
    client: Client = field(default_factory=Client)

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
    request: SessionRequest
    script: Script
    stopped: bool = False

    def wait(self) -> SessionOutcome:
        result = self.script(AgentContext(self.request))
        transcript = json.dumps({"type": "result", "result": result})
        return SessionOutcome(result=result, transcript=transcript, tokens_used=1234)

    def stop(self) -> SessionOutcome:
        self.stopped = True
        return SessionOutcome(result=None, transcript="", tokens_used=0)


@dataclass
class ScriptedAgentRuntime:
    """Runs `script` for every session and keeps every request it was given."""

    script: Script = gather_evidence_and_report
    requests: list[SessionRequest] = field(default_factory=list)

    def start(self, request: SessionRequest) -> ScriptedSession:
        self.requests.append(request)
        return ScriptedSession(request, self.script)
