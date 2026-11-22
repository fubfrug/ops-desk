"""Fixtures for agent triage: a scripted agent runtime, an empty job queue, and in-process jobs."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from asgiref.sync import async_to_sync
from django.db import connection
from procrastinate.contrib.django import app
from scripted_agent import ScriptedAgentRuntime

from ops_desk.agents import configured

QUEUE_TABLES = (
    "procrastinate_events",
    "procrastinate_periodic_defers",
    "procrastinate_jobs",
    "procrastinate_workers",
)


@pytest.fixture(autouse=True)
def empty_triage_queue(transactional_db: None) -> None:
    """Empty Procrastinate's tables. Django's flush skips them, as they are unmanaged.

    Triage tests are transactional, because the in-process worker reads jobs on its own
    connection and so only sees committed rows.
    """
    with connection.cursor() as cursor:
        cursor.execute(f"TRUNCATE {', '.join(QUEUE_TABLES)} RESTART IDENTITY CASCADE")


@pytest.fixture
def agent_runtime(monkeypatch: pytest.MonkeyPatch) -> ScriptedAgentRuntime:
    """Install a scripted agent runtime. Set `agent_runtime.script` to change what it does."""
    runtime = ScriptedAgentRuntime()
    monkeypatch.setattr(configured, "agent_runtime", lambda: runtime)
    return runtime


@pytest.fixture
def run_jobs() -> Callable[..., None]:
    """Run queued jobs in this process until the queue is empty: `run_jobs(concurrency=2)`.

    The default Django connector cannot run a worker, so the worker gets its own connector.
    """

    def run(concurrency: int = 1) -> None:
        worker_app = app.with_connector(app.connector.get_worker_connector())

        async def work() -> None:
            async with worker_app.open_async():
                await worker_app.run_worker_async(
                    wait=False, concurrency=concurrency, install_signal_handlers=False
                )

        async_to_sync(work)()

    return run
