"""Fixtures for the ADR 0006 spike: a clean queue and real worker processes."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from django.db import connection

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKER_STOP_SECONDS = 10
QUEUE_TABLES = (
    "procrastinate_events",
    "procrastinate_periodic_defers",
    "procrastinate_jobs",
    "procrastinate_workers",
)


@pytest.fixture(autouse=True)
def empty_queue(transactional_db: None) -> None:
    """Empty Procrastinate's tables before each test.

    Django's test flush skips them because Procrastinate's models are unmanaged.
    """
    with connection.cursor() as cursor:
        cursor.execute(f"TRUNCATE {', '.join(QUEUE_TABLES)} RESTART IDENTITY CASCADE")


@pytest.fixture
def start_worker() -> Iterator[Callable[[int], subprocess.Popen[bytes]]]:
    """Start real `procrastinate worker` processes against the test database.

    Each call starts one worker with the given concurrency. Teardown stops every worker.
    """
    workers: list[subprocess.Popen[bytes]] = []

    def start(concurrency: int) -> subprocess.Popen[bytes]:
        worker = subprocess.Popen(
            [
                sys.executable,
                "manage.py",
                "procrastinate",
                "worker",
                f"--concurrency={concurrency}",
            ],
            cwd=REPO_ROOT,
            env={**os.environ, "POSTGRES_DB": connection.settings_dict["NAME"]},
        )
        workers.append(worker)
        return worker

    yield start
    for worker in workers:
        stop_worker(worker)


def stop_worker(worker: subprocess.Popen[bytes]) -> None:
    worker.terminate()
    try:
        worker.wait(timeout=WORKER_STOP_SECONDS)
    except subprocess.TimeoutExpired:
        worker.kill()
        worker.wait()
