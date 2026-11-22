"""Shared fixtures: environments, users, a fake clock, a fake agent runtime, and jobs."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import UTC, datetime

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth.models import User
from django.db import connection
from fake_clock import FakeClock
from metrics_scrape import TEST_METRICS_TOKEN
from procrastinate.contrib.django import app
from pytest_django.fixtures import Settings
from scripted_agent import ScriptedAgentRuntime

from ops_desk.agents import configured as configured_agents
from ops_desk.alerts.models import AlertSource
from ops_desk.clock import time_source
from ops_desk.tenancy.models import Environment, EnvironmentRole, Organization, Role

QUEUE_TABLES = (
    "procrastinate_events",
    "procrastinate_periodic_defers",
    "procrastinate_jobs",
    "procrastinate_workers",
)


@pytest.fixture
def empty_job_queue(transactional_db: None) -> None:
    """Empty Procrastinate's tables, and let the test commit for real.

    Django's test flush skips these tables because Procrastinate's models are unmanaged.
    """
    with connection.cursor() as cursor:
        cursor.execute(f"TRUNCATE {', '.join(QUEUE_TABLES)} RESTART IDENTITY CASCADE")


@pytest.fixture(autouse=True)
def agent_runtime(monkeypatch: pytest.MonkeyPatch) -> ScriptedAgentRuntime:
    """Install a scripted agent runtime in every test, so no test ever starts Claude Code.

    Set `agent_runtime.script` to change what the fake agent does in a test.
    """
    runtime = ScriptedAgentRuntime()
    monkeypatch.setattr(configured_agents, "agent_runtime", lambda: runtime)
    return runtime


@pytest.fixture
def run_jobs() -> Callable[[], None]:
    """Run queued jobs in this process until the queue is empty.

    The worker uses its own database connection, as `manage.py procrastinate worker` does,
    so a test that runs jobs must commit (take `empty_job_queue`).
    """

    async def work() -> None:
        worker_app = app.with_connector(app.connector.get_worker_connector())
        async with worker_app.open_async():
            await worker_app.run_worker_async(
                wait=False, install_signal_handlers=False, listen_notify=False
            )

    return async_to_sync(work)


@pytest.fixture
def clock() -> Iterator[FakeClock]:
    """Stop the core's clock at 2026-11-22 12:00 UTC. Move it with `clock.advance(...)`."""
    fake = FakeClock(datetime(2026, 11, 22, 12, 0, tzinfo=UTC))
    with time_source(fake.now):
        yield fake


@pytest.fixture
def organization(db: None) -> Organization:
    return Organization.objects.create(name="Floor Watch", slug="floor-watch")


@pytest.fixture
def staging(organization: Organization) -> Environment:
    return Environment.objects.create(organization=organization, name="Staging", slug="staging")


@pytest.fixture
def production(organization: Organization) -> Environment:
    return Environment.objects.create(
        organization=organization, name="Production", slug="production"
    )


@pytest.fixture
def staging_user(staging: Environment) -> User:
    """A user who holds a role in `staging` and no role in `production`."""
    user = User.objects.create_user(username="stella", password="staging-pass")
    EnvironmentRole.objects.create(user=user, environment=staging, role=Role.OPERATOR)
    return user


@pytest.fixture
def production_user(production: Environment) -> User:
    """A user who holds a role in `production` and no role in `staging`."""
    user = User.objects.create_user(username="pat", password="production-pass")
    EnvironmentRole.objects.create(user=user, environment=production, role=Role.OPERATOR)
    return user


@pytest.fixture
def staging_source_token(staging: Environment) -> str:
    """The bearer token of an alert source that belongs to `staging`."""
    _source, token = AlertSource.issue(environment=staging, name="staging alertmanager")
    return token


@pytest.fixture
def metrics_token(settings: Settings) -> str:
    """Turn the metrics endpoint on with a known bearer token."""
    settings.METRICS_TOKEN = TEST_METRICS_TOKEN
    return TEST_METRICS_TOKEN
