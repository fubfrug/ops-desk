"""The ADR 0006 spike: does Procrastinate meet ops-desk's needs on Django 6.1 and Python 3.14?

These tests run against real Postgres with real transactions, so they use
`transactional_db`, not the default per-test transaction.
"""

from __future__ import annotations

import subprocess
import time
from collections.abc import Callable
from datetime import datetime

import pytest
from asgiref.sync import async_to_sync
from django.db import transaction
from procrastinate.contrib.django import app
from procrastinate.contrib.django.models import ProcrastinateEvent
from procrastinate.jobs import Status

from ops_desk import jobs

pytestmark = pytest.mark.django_db(transaction=True)

type StartWorker = Callable[[int], subprocess.Popen[bytes]]

LONG_JOB_SECONDS = 60
SHORT_JOB_SECONDS = 1
STALL_THRESHOLD_SECONDS = 1


def wait_until(condition: Callable[[], bool], timeout_seconds: float = 30) -> None:
    """Poll `condition` until it is true. Fail the test if the timeout passes first."""
    deadline = time.monotonic() + timeout_seconds
    while not condition():
        if time.monotonic() > deadline:
            pytest.fail(f"Condition not met within {timeout_seconds} seconds")
        time.sleep(0.2)


def job_status(job_id: int) -> Status:
    return app.job_manager.get_job_status(job_id)


class RollbackRequestedError(Exception):
    """Raised inside a test transaction to force a rollback."""


def spike_job_ids() -> list[int]:
    return [job.id for job in app.job_manager.list_jobs(task=jobs.sleep_for_spike.name)]


def test_rollback_removes_a_job_deferred_inside_atomic() -> None:
    with pytest.raises(RollbackRequestedError), transaction.atomic():
        job_id = jobs.sleep_for_spike.defer(seconds=0)
        # Visible inside the transaction, so the defer did write the job.
        assert spike_job_ids() == [job_id]
        raise RollbackRequestedError

    assert spike_job_ids() == []


def test_commit_keeps_a_job_deferred_inside_atomic() -> None:
    with transaction.atomic():
        job_id = jobs.sleep_for_spike.defer(seconds=0)

    assert spike_job_ids() == [job_id]


def kill_worker_mid_job(start_worker: StartWorker) -> int:
    """Start a long job, kill its worker with SIGKILL, and wait out the heartbeat threshold."""
    job_id = jobs.sleep_for_spike.defer(seconds=LONG_JOB_SECONDS)
    worker = start_worker(1)
    wait_until(lambda: job_status(job_id) == Status.DOING)
    worker.kill()
    worker.wait()
    time.sleep(STALL_THRESHOLD_SECONDS + 1)
    return job_id


def test_stalled_job_is_retried_after_its_worker_is_killed(start_worker: StartWorker) -> None:
    job_id = kill_worker_mid_job(start_worker)

    async_to_sync(jobs.recover_stalled_jobs)(seconds_since_heartbeat=STALL_THRESHOLD_SECONDS)

    assert job_status(job_id) == Status.TODO


def test_stalled_job_unsafe_to_retry_is_marked_failed(start_worker: StartWorker) -> None:
    job_id = kill_worker_mid_job(start_worker)

    async_to_sync(jobs.recover_stalled_jobs)(
        seconds_since_heartbeat=STALL_THRESHOLD_SECONDS,
        policy={jobs.sleep_for_spike.name: jobs.StalledJobPolicy.NEVER_RETRY},
    )

    assert job_status(job_id) == Status.FAILED


def run_two_jobs_on_one_worker(start_worker: StartWorker, lock: str | None) -> list[int]:
    """Run two short jobs on a worker that could run both at once. Return their IDs."""
    job_ids = [
        jobs.sleep_for_spike.configure(lock=lock).defer(seconds=SHORT_JOB_SECONDS) for _ in range(2)
    ]
    start_worker(2)
    wait_until(lambda: all(job_status(job_id) == Status.SUCCEEDED for job_id in job_ids))
    return job_ids


def run_interval(job_id: int) -> tuple[datetime, datetime]:
    """Return when the job started and when it succeeded, from Procrastinate's event log."""
    event_times = dict(
        ProcrastinateEvent.objects.filter(
            job_id=job_id, type__in=["started", "succeeded"]
        ).values_list("type", "at")
    )
    return event_times["started"], event_times["succeeded"]


def runs_overlap(job_ids: list[int]) -> bool:
    (first_start, first_end), (second_start, second_end) = map(run_interval, job_ids)
    return first_start < second_end and second_start < first_end


def test_two_jobs_with_the_same_lock_never_overlap(start_worker: StartWorker) -> None:
    job_ids = run_two_jobs_on_one_worker(start_worker, lock="alert-1")

    assert not runs_overlap(job_ids)


def test_two_jobs_without_a_lock_do_overlap(start_worker: StartWorker) -> None:
    """Control for the lock test: it proves the worker can run the two jobs at once."""
    job_ids = run_two_jobs_on_one_worker(start_worker, lock=None)

    assert runs_overlap(job_ids)
