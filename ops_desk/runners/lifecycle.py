"""Writes for a runner's life after enrollment: connect, heartbeat, disconnect, and revoke.

Each write that changes what a person can see goes to the audit log with its actor. The
runner is the actor for its own connection events; a user is the actor for a revoke.
"""

from __future__ import annotations

from django.contrib.auth.models import AbstractBaseUser
from django.db import transaction

from ops_desk import clock
from ops_desk.audit.log import record
from ops_desk.runners.connections import open_connections
from ops_desk.runners.identity import RunnerIdentity
from ops_desk.runners.models import Runner
from ops_desk.tenancy.identity import Actor, UserIdentity
from ops_desk.tenancy.scoping import within

REVOKED_CLOSE_REASON = "runner revoked"


def audit_runner_event(
    runner: Runner, action: str, payload: dict[str, object], actor: Actor | None = None
) -> None:
    record(
        actor=actor or RunnerIdentity(runner),
        environment=runner.environment,
        action=action,
        target_type="runner",
        target_id=str(runner.pk),
        payload=payload,
    )


def record_connect(
    runner: Runner, protocol_version: int, runner_version: str, warning: str | None
) -> None:
    with transaction.atomic():
        runner.connected = True
        runner.last_seen_at = clock.now()
        runner.protocol_version = protocol_version
        runner.runner_version = runner_version
        runner.save(
            update_fields=["connected", "last_seen_at", "protocol_version", "runner_version"]
        )
        payload = {"protocol_version": protocol_version, "runner_version": runner_version}
        audit_runner_event(runner, "runner.connect", {**payload, "warning": warning})


def record_heartbeat(runner: Runner) -> None:
    """Heartbeats change no visible fact except freshness, so they are not audited."""
    Runner.objects.filter(pk=runner.pk).update(last_seen_at=clock.now())


def record_disconnect(runner: Runner, reason: str) -> None:
    with transaction.atomic():
        Runner.objects.filter(pk=runner.pk).update(connected=False)
        audit_runner_event(runner, "runner.disconnect", {"reason": reason})


def record_refusal(runner: Runner, protocol_version: int, reason: str) -> None:
    payload = {"protocol_version": protocol_version, "reason": reason}
    with transaction.atomic():
        audit_runner_event(runner, "runner.refuse", payload)


def revoke_runner(user: AbstractBaseUser, runner: Runner) -> None:
    """Revoke the runner and drop its open connection at once.

    The caller has already checked that the user may manage runners in its environment.
    Revoking an already revoked runner changes nothing and writes no audit entry.
    """
    if runner.revoked_at is not None:
        return
    with transaction.atomic():
        runner.revoked_at = clock.now()
        runner.save(update_fields=["revoked_at"])
        audit_runner_event(runner, "runner.revoke", {}, actor=UserIdentity(user))
    open_connections.drop(runner.pk, REVOKED_CLOSE_REASON)


def is_revoked(runner: Runner) -> bool:
    return within(Runner.objects.filter(pk=runner.pk, revoked_at__isnull=False), runner).exists()
