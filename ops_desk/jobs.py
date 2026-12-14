"""Every background job in ops-desk, defined in one place.

ADR 0006 keeps all job definitions in this module, so a move to another queue stays a
contained change. Defer a job inside the same `transaction.atomic()` block as the record it
belongs to: the job then commits or rolls back with that record.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping
from enum import StrEnum

from procrastinate import JobContext, RetryStrategy
from procrastinate.contrib.django import app
from procrastinate.exceptions import AlreadyEnqueued
from procrastinate.jobs import Status

from ops_desk.agents.housekeeping import end_lost_sessions, purge_old_transcripts
from ops_desk.agents.triage import run_triage
from ops_desk.agents.triage_guards import TRIAGE_JOB, alerts_waiting_for_triage
from ops_desk.alerts.autoclose import close_expired_alerts
from ops_desk.alerts.models import Alert, AlertState
from ops_desk.alerts.scoped_reads import alerts_in_scope
from ops_desk.messaging.delivery import deliver_alert_event, notifies_operator
from ops_desk.messaging.email_fallback import email_alert_event
from ops_desk.messaging.seam import MessengerUnavailableError
from ops_desk.tenancy.identity import SystemTimer

logger = logging.getLogger(__name__)

# Finished jobs, failed ones included, stay this long for debugging, then the purge deletes
# them. The audit log, not the queue, is the record of what happened.
FINISHED_JOB_RETENTION_HOURS = 30 * 24

# A job counts as stalled when its worker has sent no heartbeat for this long. Procrastinate
# workers send a heartbeat every 10 seconds by default.
STALLED_WORKER_SECONDS = 30


class StalledJobPolicy(StrEnum):
    """What the stalled-job recovery does with a job whose worker died mid-job (ADR 0006)."""

    RETRY = "retry"
    # For a job that sends an action or a break-glass command to the runner (slice 3). Its
    # stalled job is marked failed instead, because running it twice could act twice.
    NEVER_RETRY = "never-retry"


# Every job type's stalled-job policy. No slice 1 job sends an action, so all are safe to
# retry. A job type missing here is treated as never-retry, and a test fails until it is added.
STALLED_JOB_POLICY: dict[str, StalledJobPolicy] = {
    "retry_stalled_jobs": StalledJobPolicy.RETRY,
    # Also retried with backoff when the chat app is down (`TOPIC_POST_RETRY`).
    "post_alert_event": StalledJobPolicy.RETRY,
    "send_fallback_email": StalledJobPolicy.RETRY,
    # A retried triage skips an alert that is no longer `open`; the sweep ends its lost session.
    "triage_alert": StalledJobPolicy.RETRY,
    "sweep_triage": StalledJobPolicy.RETRY,
    "autoclose_resolved_alerts": StalledJobPolicy.RETRY,
    "purge_agent_transcripts": StalledJobPolicy.RETRY,
    "purge_finished_jobs": StalledJobPolicy.RETRY,
    "sleep_for_spike": StalledJobPolicy.RETRY,
}


async def recover_stalled_jobs(
    seconds_since_heartbeat: float = STALLED_WORKER_SECONDS,
    policy: Mapping[str, StalledJobPolicy] = STALLED_JOB_POLICY,
) -> None:
    """Retry jobs whose worker died mid-job, or mark them failed if they must not run twice.

    Slice 3 adds posting to the alert and notifying an approver for a failed unsafe job.
    """
    stalled_jobs = await app.job_manager.get_stalled_jobs(
        seconds_since_heartbeat=seconds_since_heartbeat
    )
    for job in stalled_jobs:
        if policy.get(job.task_name, StalledJobPolicy.NEVER_RETRY) is StalledJobPolicy.RETRY:
            logger.info(f"Retrying stalled job {job.id} ({job.task_name})")
            await app.job_manager.retry_job(job)
            continue
        logger.warning(f"Marking stalled job {job.id} ({job.task_name}) failed, not retried")
        await app.job_manager.finish_job(job, status=Status.FAILED, delete_job=False)


@app.periodic(cron="* * * * *")
@app.task(name="retry_stalled_jobs", queueing_lock="retry_stalled_jobs")
async def retry_stalled_jobs(timestamp: int) -> None:
    await recover_stalled_jobs()


# A topic post that cannot reach the chat app tries again after 2, 4, 8, ... seconds, 10 times
# in all: about 34 minutes. The per-alert lock is `ordered`, so a post waiting for its retry
# holds back the alert's later posts, and the topic keeps the timeline's order.
TOPIC_POST_RETRY = RetryStrategy(
    max_attempts=10, exponential_wait=2, retry_exceptions=[MessengerUnavailableError]
)


@app.task(name="post_alert_event", retry=TOPIC_POST_RETRY, pass_context=True)
def post_alert_event(context: JobContext, audit_entry_id: int) -> None:
    """Post one alert event to the alert's topic. Queued with a per-alert lock, so posts keep order.

    If the messenger cannot be reached, the job retries with backoff (`TOPIC_POST_RETRY`). An
    event that would ring the operator also goes to email on the first failure, through
    `send_fallback_email`, so the operator hears at once and only once.
    """
    try:
        deliver_alert_event(audit_entry_id)
    except MessengerUnavailableError:
        first_attempt = context.job.attempts == 0
        if first_attempt and notifies_operator(audit_entry_id):
            send_fallback_email.defer(audit_entry_id=audit_entry_id)
        raise


# SMTP failures raise OSError (smtplib.SMTPException is one). Retry them for about 10 minutes.
@app.task(
    name="send_fallback_email",
    retry=RetryStrategy(max_attempts=5, linear_wait=60, retry_exceptions=[OSError]),
)
def send_fallback_email(audit_entry_id: int) -> None:
    """Email one alert event to the operator because the chat app could not be reached."""
    email_alert_event(audit_entry_id)


@app.task(name="triage_alert")
def triage_alert(alert_id: int) -> None:
    """Triage one alert with an agent session. Queue it with `queue_triage`, never directly.

    When the session ends, its slot is free, so the job queues every alert still waiting, in
    every environment, because the slots are shared by the whole deployment.
    """
    if run_triage(alert_id):
        queue_every_waiting_triage(TRIAGE_JOB)


def queue_every_waiting_triage(identity: SystemTimer) -> None:
    """Queue triage for every alert still waiting for one, environment by environment."""
    open_alerts = alerts_in_scope(identity).filter(state=AlertState.OPEN)
    environment_ids = open_alerts.values_list("environment_id", flat=True)
    for environment_id in set(environment_ids):
        queue_waiting_triages(environment_id)


def queue_waiting_triages(environment_id: int) -> None:
    """Queue triage for every alert in the environment that is still waiting for one.

    The queueing lock drops an alert whose triage is already queued. Call this outside a
    transaction: a dropped duplicate raises inside the database.
    """
    for alert in alerts_waiting_for_triage(environment_id):
        try:
            lock = triage_lock(alert.pk)
            triage_alert.configure(lock=lock, queueing_lock=lock).defer(alert_id=alert.pk)
        except AlreadyEnqueued:
            continue


def queue_triage(alert: Alert) -> None:
    """Queue triage for an alert that just opened or reopened, inside the caller's transaction.

    The per-alert lock runs one triage job per alert at a time. The job itself skips an alert
    that is no longer `open`, so a duplicate or retried job never starts a second session.
    """
    triage_alert.configure(lock=triage_lock(alert.pk)).defer(alert_id=alert.pk)


def triage_lock(alert_id: int) -> str:
    """The per-alert job lock. Both queueing paths must use it to exclude each other."""
    return f"alert-triage:{alert_id}"


@app.periodic(cron="*/5 * * * *")
@app.task(name="autoclose_resolved_alerts", queueing_lock="autoclose_resolved_alerts")
def autoclose_resolved_alerts(timestamp: int) -> None:
    """Close resolved alerts whose autoclose window has ended. The time comes from the clock."""
    closed = close_expired_alerts()
    logger.info(f"Autoclose closed {closed} resolved alerts")


TRIAGE_SWEEP = SystemTimer(job="sweep_triage")


@app.periodic(cron="* * * * *")
@app.task(name="sweep_triage", queueing_lock="sweep_triage")
def sweep_triage(timestamp: int) -> None:
    """End lost agent sessions, then queue triage for every alert still waiting for one.

    This backs up the hand-off in `triage_alert`, which a crashed job never reaches.
    """
    end_lost_sessions()
    queue_every_waiting_triage(TRIAGE_SWEEP)


@app.periodic(cron="17 3 * * *")
@app.task(name="purge_agent_transcripts", queueing_lock="purge_agent_transcripts")
def purge_agent_transcripts(timestamp: int) -> None:
    """Empty agent transcripts older than each environment's `transcript_retention_days`."""
    purge_old_transcripts()


@app.periodic(cron="47 3 * * *")
@app.task(name="purge_finished_jobs", queueing_lock="purge_finished_jobs")
async def purge_finished_jobs(timestamp: int) -> None:
    """Delete jobs that finished more than `FINISHED_JOB_RETENTION_HOURS` ago (ADR 0006)."""
    await app.job_manager.delete_old_jobs(
        nb_hours=FINISHED_JOB_RETENTION_HOURS,
        include_failed=True,
        include_cancelled=True,
        include_aborted=True,
    )


@app.task(name="sleep_for_spike")
def sleep_for_spike(seconds: float) -> None:
    """Sleep, then finish. The ADR 0006 spike tests use this job and nothing else does."""
    time.sleep(seconds)
