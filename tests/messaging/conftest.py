"""Fixtures for the messaging tests: a fake messenger, the job worker, and the bot loop.

Every test here commits for real, because the Procrastinate worker reads jobs and records
from its own database connection.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from asgiref.sync import async_to_sync
from fake_messenger import FakeMessenger
from procrastinate.contrib.django import app

from ops_desk.alerts.models import AlertSource
from ops_desk.messaging import configured
from ops_desk.messaging.bot import poll_once
from ops_desk.tenancy.models import Environment


@pytest.fixture
def messenger(empty_job_queue: None, monkeypatch: pytest.MonkeyPatch) -> FakeMessenger:
    """The fake messenger, installed as the core's messenger for this test."""
    fake = FakeMessenger()
    monkeypatch.setattr(configured, "messenger", lambda: fake)
    return fake


@pytest.fixture
def run_jobs() -> Callable[[], None]:
    """Run queued jobs in this process until the queue is empty.

    The worker uses its own database connection, as `manage.py procrastinate worker` does.
    """

    async def work() -> None:
        worker_app = app.with_connector(app.connector.get_worker_connector())
        async with worker_app.open_async():
            await worker_app.run_worker_async(
                wait=False, install_signal_handlers=False, listen_notify=False
            )

    return async_to_sync(work)


@pytest.fixture
def bot(messenger: FakeMessenger, run_jobs: Callable[[], None]) -> Callable[[], None]:
    """Run one pass of the bot loop over the fake inbox, then the jobs it queued."""

    def run() -> None:
        poll_once(messenger)
        run_jobs()

    return run


@pytest.fixture
def staging_source_token(staging: Environment) -> str:
    _source, token = AlertSource.issue(environment=staging, name="staging alertmanager")
    return token
