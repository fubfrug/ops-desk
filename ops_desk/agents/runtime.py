"""The agent runtime seam (ADR 0003): start an agent session, wait for it, or stop it.

The core hands a runtime everything a session needs and nothing more: the prompt, the alert's
MCP endpoint, a session token for that endpoint, a model, a budget, and the alert's
environment's own model provider API key (ADR 0022). The runtime never
gets environment credentials; the agent reaches the environment only through MCP tools.
Headless Claude Code (`ops_desk.agents.claude_code`) is the one adapter in slice 1.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class AgentRuntimeError(Exception):
    """The runtime could not start or run the session, such as a missing binary or API key."""


@dataclass(frozen=True)
class SessionRequest:
    """One agent session to start.

    `session_token` is the bearer token for `mcp_url`. It is a secret: never log it.
    `model` is a name the runtime understands, such as Claude Code's `sonnet` alias.
    `api_key` is the alert's environment's Anthropic API key, or "" if it has none. It is a
    secret: never log it.
    """

    prompt: str
    mcp_url: str
    session_token: str
    model: str
    token_budget: int
    time_budget_seconds: int
    api_key: str

    def __repr__(self) -> str:
        return f"SessionRequest(mcp_url={self.mcp_url!r}, model={self.model!r})"


@dataclass(frozen=True)
class SessionOutcome:
    """What a session left behind.

    `result` is the agent's structured result, or None if it gave none (for example, when
    it was stopped). `transcript` is the runtime's full record of the session as text.
    `SessionOutcome()` is the empty outcome of a session that left nothing.
    """

    result: dict[str, object] | None = None
    transcript: str = ""
    tokens_used: int = 0


class RunningSession(Protocol):
    def wait_for_end(self, timeout_seconds: float) -> bool:
        """Block until the agent finishes or the timeout passes. Return True if it finished."""
        ...

    def tokens_so_far(self) -> int:
        """Model tokens the session has used so far, counted the way `tokens_used` is."""
        ...

    def wait(self) -> SessionOutcome:
        """Block until the agent finishes, then return what it left behind."""
        ...

    def stop(self) -> SessionOutcome:
        """End the session now, and return what it left behind so far."""
        ...


class AgentRuntime(Protocol):
    def start(self, request: SessionRequest) -> RunningSession:
        """Start the session and return at once.

        Raises:
            AgentRuntimeError: the session could not start.
        """
        ...
