"""The agent session as a scoping-layer identity and an audit actor (ADR 0008)."""

from __future__ import annotations

from dataclasses import dataclass

from django.db.models import QuerySet

from ops_desk.agents.models import AgentSession
from ops_desk.tenancy.identity import ActorType
from ops_desk.tenancy.models import Environment


@dataclass(frozen=True)
class AgentSessionIdentity:
    """One agent session. It reads only its alert's environment.

    Its token reaches only its own alert's MCP endpoint; `ops_desk.evidence.mcp` checks that.
    """

    session: AgentSession

    @property
    def actor_type(self) -> ActorType:
        return ActorType.AGENT_SESSION

    @property
    def actor_id(self) -> str:
        return str(self.session.pk)

    def readable_environments(self) -> QuerySet[Environment]:
        return Environment.objects.filter(pk=self.session.environment_id)
