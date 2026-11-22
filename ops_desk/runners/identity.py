"""The runner as a scoping-layer identity and an audit actor (ADR 0008)."""

from __future__ import annotations

from dataclasses import dataclass

from django.db.models import QuerySet

from ops_desk.runners.models import Runner
from ops_desk.tenancy.identity import ActorType
from ops_desk.tenancy.models import Environment


@dataclass(frozen=True)
class RunnerIdentity:
    """An enrolled runner. It reads only its own environment, and nothing once revoked."""

    runner: Runner

    @property
    def actor_type(self) -> ActorType:
        return ActorType.RUNNER

    @property
    def actor_id(self) -> str:
        return str(self.runner.pk)

    def readable_environments(self) -> QuerySet[Environment]:
        if self.runner.revoked_at is not None:
            return Environment.objects.none()
        return Environment.objects.filter(pk=self.runner.environment_id)
