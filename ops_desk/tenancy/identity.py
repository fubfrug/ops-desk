"""Acting identities: who is asking, as the scoping layer and the audit log see it.

The scoping layer knows five identity types: user, agent session, runner, system timer, and
command line. This module holds `UserIdentity`, `SystemTimer`, and `CommandLine`; the agent
session and runner identities live in their own apps. Each identity type is a small class with
the same three members, so the scoping layer and the audit log need no change when one arrives.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from django.contrib.auth.models import AbstractBaseUser
from django.db import models
from django.db.models import QuerySet

from ops_desk.tenancy.models import Environment


class ActorType(models.TextChoices):
    """Every kind of actor an audit entry can name.

    `ALERT_SOURCE` is an audit actor only, not a scoping identity: an alert source writes
    alerts (ticket #4) but never reads through the scoping layer.

    `COMMAND_LINE` names an operator running a setup command on the host, such as
    `create_environment`. Its ID is the command name (ADR 0023).

    `UNAUTHENTICATED` names a refused request that proved no identity, such as a webhook call
    with a bad token. Its ID is the client address. Only such entries may lack an
    environment (ADR 0010).
    """

    USER = "user"
    AGENT_SESSION = "agent_session"
    RUNNER = "runner"
    SYSTEM_TIMER = "system_timer"
    ALERT_SOURCE = "alert_source"
    UNAUTHENTICATED = "unauthenticated"
    COMMAND_LINE = "command_line"


class Actor(Protocol):
    """Anything that can be named as the actor of an audit entry."""

    @property
    def actor_type(self) -> ActorType: ...

    @property
    def actor_id(self) -> str: ...


class Identity(Actor, Protocol):
    """An actor that reads through the scoping layer."""

    def readable_environments(self) -> QuerySet[Environment]: ...


@dataclass(frozen=True)
class UserIdentity:
    """A logged-in human. The user may read each environment they hold any role in."""

    user: AbstractBaseUser

    @property
    def actor_type(self) -> ActorType:
        return ActorType.USER

    @property
    def actor_id(self) -> str:
        return str(self.user.pk)

    def readable_environments(self) -> QuerySet[Environment]:
        return Environment.objects.filter(roles__user=self.user)


@dataclass(frozen=True)
class SystemTimer:
    """A background job acting on its own. `job` names it in audit entries, such as `autoclose`.

    Periodic jobs and queued jobs (triage, topic posts) both read as a system timer. It may
    read every environment, because its jobs sweep all of them or act on a record named in
    the job's arguments.
    """

    job: str

    @property
    def actor_type(self) -> ActorType:
        return ActorType.SYSTEM_TIMER

    @property
    def actor_id(self) -> str:
        return self.job

    def readable_environments(self) -> QuerySet[Environment]:
        return Environment.objects.all()


@dataclass(frozen=True)
class CommandLine:
    """An operator running a management command on the core host, such as `grant_role`.

    Shell access to the core host already grants everything, so it may read every
    environment. `command` names it in audit entries (ADR 0023).
    """

    command: str

    @property
    def actor_type(self) -> ActorType:
        return ActorType.COMMAND_LINE

    @property
    def actor_id(self) -> str:
        return self.command

    def readable_environments(self) -> QuerySet[Environment]:
        return Environment.objects.all()
