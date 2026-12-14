"""Fixtures for runner tests: an enrolled runner, and a core and runner on an in-memory link."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass

import pytest
from asgiref.sync import sync_to_async
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from django.contrib.auth.models import User
from django.test import Client

from ops_desk.alerts.models import Alert
from ops_desk.runners.gateway import serve_runner
from ops_desk.tenancy.models import Environment
from runner.credentials import RunnerCredentials
from runner_protocol.messages import PROTOCOL_VERSION
from runner_protocol.signing import public_key_text
from runner_protocol.transport import InMemoryTransport, memory_transport_pair


def enroll_through_api(client: Client, user: User, environment_slug: str) -> RunnerCredentials:
    """Enroll a runner the way `python -m runner enroll` does, through the JSON API."""
    client.force_login(user)
    token = client.post(
        "/api/runners/enrollment-tokens/",
        {"environment": environment_slug},
        content_type="application/json",
    ).json()["token"]
    client.logout()
    private_key = Ed25519PrivateKey.generate()
    body = {"token": token, "public_key": public_key_text(private_key), "name": "ops-1"}
    reply = client.post("/api/runners/enroll/", body, content_type="application/json").json()
    return RunnerCredentials(reply["runner_id"], "http://core.test", private_key)


@pytest.fixture
def enroll_runner(client: Client) -> Callable[[User, str], RunnerCredentials]:
    """Enroll a runner in an environment as a user: `enroll_runner(user, "production")`."""
    return lambda user, environment_slug: enroll_through_api(client, user, environment_slug)


@pytest.fixture
def staging_runner(client: Client, staging: Environment, staging_user: User) -> RunnerCredentials:
    return enroll_through_api(client, staging_user, "staging")


@dataclass
class CoreLink:
    """The runner's end of an in-memory connection to a core gateway running in a task."""

    runner_end: InMemoryTransport
    core_end: InMemoryTransport
    gateway: asyncio.Task[None]


@asynccontextmanager
async def open_core_link(current_version: int = PROTOCOL_VERSION) -> AsyncIterator[CoreLink]:
    """Start a core gateway on an in-memory transport. Close and wait for it on exit."""
    core_end, runner_end = memory_transport_pair()
    gateway = asyncio.create_task(serve_runner(core_end, current_version=current_version))
    try:
        yield CoreLink(runner_end, core_end, gateway)
    finally:
        await runner_end.close("test finished")
        await asyncio.wait_for(gateway, timeout=5)


type LinkOpener = Callable[..., AbstractAsyncContextManager[CoreLink]]


@pytest.fixture
def core_link() -> LinkOpener:
    """Open an in-memory link to a core gateway: `async with core_link(current_version=7)`."""
    return open_core_link


@pytest.fixture
def api_get(client: Client, staging_user: User) -> Callable[[str], object]:
    """Read a JSON API path as the staging user from async test code."""
    client.force_login(staging_user)

    async def get(path: str) -> object:
        response = await sync_to_async(client.get)(path)
        return response.json()

    return get


@pytest.fixture
def staging_alert(staging: Environment) -> Alert:
    return Alert.objects.create(
        environment=staging, title="HighLoad on web-1", alert_name="HighLoad"
    )


@pytest.fixture
def production_alert(production: Environment) -> Alert:
    return Alert.objects.create(environment=production, title="DiskFull on db-1")
