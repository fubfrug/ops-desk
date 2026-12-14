"""Housekeeping jobs: the transcript purge, the finished-job purge, and the stalled-job policy.

The purges run as Procrastinate jobs in-process. Results are read through the JSON API,
except the queue's own tables, which only Procrastinate exposes.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta

import pytest
from alert_reads import alert_as_operator, items_of_kind
from alerts.alertmanager_payloads import open_alert
from django.contrib.auth.models import User
from django.db import connection
from django.test import Client
from fake_clock import FakeClock
from procrastinate.contrib.django import app
from procrastinate.contrib.django.models import ProcrastinateJob

from ops_desk import jobs

pytestmark = pytest.mark.usefixtures("empty_job_queue")


def test_transcripts_older_than_the_retention_are_purged_and_the_rest_is_kept(
    client: Client,
    clock: FakeClock,
    staging_source_token: str,
    staging_user: User,
    run_jobs: Callable[[], None],
) -> None:
    old_alert = open_alert(client, staging_source_token, host="web-1")
    run_jobs()
    clock.advance(timedelta(days=2))
    recent_alert = open_alert(client, staging_source_token, host="web-2")
    run_jobs()
    clock.advance(timedelta(days=364))  # The default `transcript_retention_days` is 365.

    jobs.purge_agent_transcripts.defer(timestamp=0)
    run_jobs()

    old = alert_as_operator(client, staging_user, old_alert)
    [old_session] = old["agent_sessions"]
    assert old_session["transcript"] == ""
    assert old_session["result"]["findings"]
    assert len(items_of_kind(old, "triage_result")) == 1
    [recent_session] = alert_as_operator(client, staging_user, recent_alert)["agent_sessions"]
    assert recent_session["transcript"] != ""


def test_the_transcript_retention_is_a_setting(
    client: Client,
    clock: FakeClock,
    staging_source_token: str,
    staging_user: User,
    run_jobs: Callable[[], None],
) -> None:
    client.force_login(staging_user)
    client.put(
        "/api/environments/staging/settings/transcript_retention_days/",
        {"value": 30},
        content_type="application/json",
    )
    alert_id = open_alert(client, staging_source_token)
    run_jobs()
    clock.advance(timedelta(days=31))

    jobs.purge_agent_transcripts.defer(timestamp=0)
    run_jobs()

    [session] = alert_as_operator(client, staging_user, alert_id)["agent_sessions"]
    assert session["transcript"] == ""


def age_job(job_id: int, days: int) -> None:
    """Move every event of a finished job `days` into the past, as if it ran then."""
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE procrastinate_events SET at = at - make_interval(days => %s) WHERE job_id = %s",
            [days, job_id],
        )


def test_finished_jobs_past_the_retention_are_purged(run_jobs: Callable[[], None]) -> None:
    old_job = jobs.sleep_for_spike.defer(seconds=0)
    recent_job = jobs.sleep_for_spike.defer(seconds=0)
    run_jobs()
    age_job(old_job, days=31)
    waiting_job = jobs.sleep_for_spike.configure(schedule_in={"hours": 1}).defer(seconds=0)

    jobs.purge_finished_jobs.defer(timestamp=0)
    run_jobs()

    remaining = set(ProcrastinateJob.objects.values_list("id", flat=True))
    assert old_job not in remaining
    assert {recent_job, waiting_job} <= remaining


def test_every_job_type_has_a_stalled_job_policy_and_slice_1_retries_them_all() -> None:
    own_tasks = {name for name in app.tasks if "procrastinate.builtin_tasks" not in name}

    assert set(jobs.STALLED_JOB_POLICY) == own_tasks
    assert set(jobs.STALLED_JOB_POLICY.values()) == {jobs.StalledJobPolicy.RETRY}
