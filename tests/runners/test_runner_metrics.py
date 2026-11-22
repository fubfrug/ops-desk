"""The metrics endpoint exports each runner's connection state and protocol version."""

from __future__ import annotations

from collections.abc import Callable

from asgiref.sync import async_to_sync, sync_to_async
from django.contrib.auth.models import User
from django.test import Client
from metrics_scrape import scrape

from runner.credentials import RunnerCredentials
from runner.session import handshake
from runner_protocol.messages import PROTOCOL_VERSION


def runner_labels(credentials: RunnerCredentials) -> str:
    return f'environment="staging",runner="ops-1",runner_id="{credentials.runner_id}"'


def test_a_connected_runner_reads_as_connected_with_its_protocol_version(
    staging_runner: RunnerCredentials, core_link: Callable, client: Client, metrics_token: str
) -> None:
    async def scenario() -> dict[str, float]:
        async with core_link() as link:
            await handshake(link.runner_end, staging_runner)
            return await sync_to_async(scrape)(client)

    samples = async_to_sync(scenario)()

    labels = runner_labels(staging_runner)
    assert samples[f"ops_desk_runner_connected{{{labels}}}"] == 1
    assert samples[f"ops_desk_runner_protocol_version{{{labels}}}"] == PROTOCOL_VERSION


def test_a_disconnected_runner_reads_as_disconnected(
    staging_runner: RunnerCredentials, core_link: Callable, client: Client, metrics_token: str
) -> None:
    async def scenario() -> None:
        async with core_link() as link:
            await handshake(link.runner_end, staging_runner)

    async_to_sync(scenario)()
    samples = scrape(client)

    labels = runner_labels(staging_runner)
    assert samples[f"ops_desk_runner_connected{{{labels}}}"] == 0
    assert samples[f"ops_desk_runner_protocol_version{{{labels}}}"] == PROTOCOL_VERSION


def test_a_runner_that_never_connected_reads_as_disconnected(
    staging_runner: RunnerCredentials, client: Client, metrics_token: str
) -> None:
    samples = scrape(client)

    labels = runner_labels(staging_runner)
    assert samples[f"ops_desk_runner_connected{{{labels}}}"] == 0
    assert f"ops_desk_runner_protocol_version{{{labels}}}" not in samples


def test_a_revoked_runner_is_not_exported(
    staging_runner: RunnerCredentials, client: Client, staging_user: User, metrics_token: str
) -> None:
    client.force_login(staging_user)
    client.post(f"/runners/{staging_runner.runner_id}/revoke/")
    client.logout()

    samples = scrape(client)

    assert not any(f'runner_id="{staging_runner.runner_id}"' in series for series in samples)
