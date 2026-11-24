"""The runner page shows each runner's state and version, enrolls, and revokes."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from asgiref.sync import async_to_sync, sync_to_async
from django.contrib.auth.models import User
from django.test import Client

from ops_desk.tenancy.models import Environment
from runner import RUNNER_VERSION
from runner.credentials import RunnerCredentials
from runner.session import handshake
from runner_protocol.messages import PROTOCOL_VERSION


@pytest.mark.django_db
def test_runner_page_without_login_redirects_to_login(client: Client) -> None:
    response = client.get("/runners/")

    assert response.status_code == 302
    assert response["Location"].startswith("/accounts/login/")


def test_page_shows_a_connected_runner_online_with_its_versions(
    staging_runner: RunnerCredentials, core_link: Callable, client: Client, staging_user: User
) -> None:
    client.force_login(staging_user)

    async def scenario() -> str:
        async with core_link() as link:
            await handshake(link.runner_end, staging_runner)
            response = await sync_to_async(client.get)("/runners/")
            return response.content.decode()

    page = async_to_sync(scenario)()

    assert "ops-1" in page
    assert "online" in page
    assert f"protocol {PROTOCOL_VERSION}" in page
    assert f"runner {RUNNER_VERSION}" in page


def test_page_shows_a_disconnected_runner_offline(
    staging_runner: RunnerCredentials, core_link: Callable, client: Client, staging_user: User
) -> None:
    client.force_login(staging_user)

    async def scenario() -> str:
        async with core_link() as link:
            await handshake(link.runner_end, staging_runner)
        response = await sync_to_async(client.get)("/runners/")
        return response.content.decode()

    page = async_to_sync(scenario)()

    assert ">offline</span></td>" in page


def test_page_hides_runners_from_other_environments(
    client: Client,
    staging: Environment,
    production_user: User,
    staging_user: User,
    enroll_runner: Callable,
) -> None:
    enroll_runner(production_user, "production")
    client.force_login(staging_user)

    page = client.get("/runners/").content.decode()

    assert "ops-1" not in page
    assert "production" not in page


def test_page_creates_a_token_and_shows_the_enroll_command_once(
    client: Client, staging: Environment, staging_user: User
) -> None:
    client.force_login(staging_user)

    response = client.post("/runners/enroll/", {"environment": "staging"})

    page = response.content.decode()
    assert response.status_code == 200
    assert "<code>odt_" in page
    assert "OPS_DESK_ENROLLMENT_TOKEN=odt_" not in page
    assert "read -rs OPS_DESK_ENROLLMENT_TOKEN" in page
    assert "docker compose run --rm enroll" in page
    assert "OPS_DESK_CORE_URL=https://ops.example.com" in page
    assert "expires" in page


def test_page_revokes_a_runner(
    staging_runner: RunnerCredentials, client: Client, staging_user: User
) -> None:
    client.force_login(staging_user)

    response = client.post(f"/runners/{staging_runner.runner_id}/revoke/", follow=True)

    assert response.status_code == 200
    assert "revoked" in response.content.decode()
