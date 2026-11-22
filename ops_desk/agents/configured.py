"""Which agent runtime the core uses. Always call it as `configured.agent_runtime()`.

Tests replace `agent_runtime` on this module with a scripted fake, so callers must look it
up through the module at call time.
"""

from __future__ import annotations

from django.conf import settings

from ops_desk.agents.claude_code import ClaudeCodeRuntime
from ops_desk.agents.runtime import AgentRuntime


def agent_runtime() -> AgentRuntime:
    """Return the runtime. Slice 1 has one adapter: headless Claude Code."""
    return ClaudeCodeRuntime(binary=settings.CLAUDE_CODE_BINARY, api_key=settings.ANTHROPIC_API_KEY)
