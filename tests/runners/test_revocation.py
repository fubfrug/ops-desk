"""Revoking a runner drops its connection at once and refuses every reconnection."""

from __future__ import annotations

import asyncio
from collections.abc import Callable

import pytest
from asgiref.sync import async_to_sync, sync_to_async
from django.contrib.auth.models import User
from django.test import Client

from ops_desk.tenancy.models import Environment, EnvironmentRole, Role
from runner.credentials import RunnerCredentials
from runner.session import HandshakeRefusedError, handshake
from runner_protocol.transport import TransportClosedError


def revoke_url(credentials: RunnerCredentials) -> str:
    return f"/api/runners/{credentials.runner_id}/revoke/"


def test_revoke_drops_the_open_connection_at_once(
    staging_runner: RunnerCredentials, core_link: Callable, client: Client, staging_user: User
) -> None:
    client.force_login(staging_user)

    async def scenario() -> tuple[int, str]:
        async with core_link() as link:
            await handshake(link.runner_end, staging_runner)
            response = await sync_to_async(client.post)(revoke_url(staging_runner))
            with pytest.raises(TransportClosedError) as closed:
                async with asyncio.timeout(2):
                    await link.runner_end.receive()
            return response.status_code, str(closed.value)

    status, close_reason = async_to_sync(scenario)()

    assert status == 200
    assert close_reason == "runner revoked"


def test_revoked_runner_cannot_reconnect(
    staging_runner: RunnerCredentials, core_link: Callable, client: Client, staging_user: User
) -> None:
    client.force_login(staging_user)
    client.post(revoke_url(staging_runner))

    async def scenario() -> None:
        async with core_link() as link:
            await handshake(link.runner_end, staging_runner)

    with pytest.raises(HandshakeRefusedError, match="revoked"):
        async_to_sync(scenario)()


def test_revoked_runner_shows_revoked_and_the_revoke_is_audited(
    staging_runner: RunnerCredentials, client: Client, staging_user: User
) -> None:
    client.force_login(staging_user)

    client.post(revoke_url(staging_runner))

    runner = client.get("/api/runners/").json()["runners"][0]
    assert runner["state"] == "revoked"
    entries = client.get("/api/audit/").json()["entries"]
    revoke = next(entry for entry in entries if entry["action"] == "runner.revoke")
    assert (revoke["actor_type"], revoke["actor_id"]) == ("user", str(staging_user.pk))
    assert revoke["target"] == {"type": "runner", "id": staging_runner.runner_id}


def test_runner_in_another_environment_is_not_found(
    client: Client,
    production: Environment,
    production_user: User,
    staging_user: User,
    enroll_runner: Callable,
) -> None:
    production_runner = enroll_runner(production_user, "production")
    client.force_login(staging_user)

    response = client.post(revoke_url(production_runner))

    assert response.status_code == 404


def test_viewer_may_not_revoke(
    staging_runner: RunnerCredentials, client: Client, staging: Environment
) -> None:
    viewer = User.objects.create_user(username="vera", password="viewer-pass")
    EnvironmentRole.objects.create(user=viewer, environment=staging, role=Role.VIEWER)
    client.force_login(viewer)

    response = client.post(revoke_url(staging_runner))

    assert response.status_code == 403


@pytest.mark.django_db
def test_revoke_without_login_is_refused(client: Client) -> None:
    response = client.post("/api/runners/1/revoke/")

    assert response.status_code == 401
