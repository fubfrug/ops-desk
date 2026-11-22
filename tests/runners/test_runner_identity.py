"""A runner is a scoping-layer identity: it reads its own environment only."""

from __future__ import annotations

from collections.abc import Callable

from django.contrib.auth.models import User
from django.test import Client

from ops_desk.audit.models import AuditEntry
from ops_desk.runners.identity import RunnerIdentity
from ops_desk.runners.models import Runner
from ops_desk.tenancy.models import Environment
from ops_desk.tenancy.scoping import readable_environments, scoped
from runner.credentials import RunnerCredentials


def identity_of(credentials: RunnerCredentials) -> RunnerIdentity:
    return RunnerIdentity(Runner.objects.get(pk=int(credentials.runner_id)))


def test_runner_reads_only_its_own_environment(
    staging_runner: RunnerCredentials, staging: Environment, production: Environment
) -> None:
    environments = readable_environments(identity_of(staging_runner))

    assert list(environments) == [staging]


def test_runner_sees_its_own_audit_entries_and_none_from_another_environment(
    staging_runner: RunnerCredentials,
    client: Client,
    production: Environment,
    production_user: User,
    enroll_runner: Callable,
) -> None:
    enroll_runner(production_user, "production")

    entries = scoped(AuditEntry.objects.all(), identity_of(staging_runner))

    assert {entry.environment.slug for entry in entries} == {"staging"}


def test_revoked_runner_reads_nothing(
    staging_runner: RunnerCredentials, client: Client, staging_user: User
) -> None:
    client.force_login(staging_user)
    client.post(f"/api/runners/{staging_runner.runner_id}/revoke/")

    assert not readable_environments(identity_of(staging_runner)).exists()
