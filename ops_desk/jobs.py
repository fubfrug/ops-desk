"""Every background job in ops-desk, defined in one place.

ADR 0006 keeps all job definitions in this module, so a move to another queue stays a
contained change. Defer a job inside the same `transaction.atomic()` block as the record it
belongs to: the job then commits or rolls back with that record.
"""

from __future__ import annotations

import logging
import time

from procrastinate import RetryStrategy
from procrastinate.contrib.django import app
from procrastinate.exceptions import AlreadyEnqueued
from procrastinate.jobs import Status

from ops_desk.agents.triage import run_triage
from ops_desk.agents.triage_guards import cases_waiting_for_triage
from ops_desk.cases.autoclose import close_expired_cases
from ops_desk.cases.models import Case
from ops_desk.messaging.delivery import deliver_case_event, notifies_operator
from ops_desk.messaging.email_fallback import email_case_event
from ops_desk.messaging.seam import MessengerUnavailableError

logger = logging.getLogger(__name__)

# A job counts as stalled when its worker has sent no heartbeat for this long. Procrastinate
# workers send a heartbeat every 10 seconds by default.
STALLED_WORKER_SECONDS = 30

# Task names that must never run twice: jobs that send an action or a break-glass command to
# the runner (ADR 0006). A stalled job of one of these types is marked failed instead of
# retried. Slice 1 has none, so every job type is safe to retry.
NEVER_RETRY: frozenset[str] = frozenset()


async def recover_stalled_jobs(
    seconds_since_heartbeat: float = STALLED_WORKER_SECONDS,
    never_retry: frozenset[str] = NEVER_RETRY,
) -> None:
    """Retry jobs whose worker died mid-job, or mark them failed if they must not run twice.

    Slice 3 adds posting to the case and notifying an approver for a failed unsafe job.
    """
    stalled_jobs = await app.job_manager.get_stalled_jobs(
        seconds_since_heartbeat=seconds_since_heartbeat
    )
    for job in stalled_jobs:
        if job.task_name in never_retry:
            logger.warning(f"Marking stalled job {job.id} ({job.task_name}) failed, not retried")
            await app.job_manager.finish_job(job, status=Status.FAILED, delete_job=False)
            continue
        logger.info(f"Retrying stalled job {job.id} ({job.task_name})")
        await app.job_manager.retry_job(job)


@app.periodic(cron="* * * * *")
@app.task(name="retry_stalled_jobs", queueing_lock="retry_stalled_jobs")
async def retry_stalled_jobs(timestamp: int) -> None:
    await recover_stalled_jobs()


@app.task(name="post_case_event")
def post_case_event(audit_entry_id: int) -> None:
    """Post one case event to the case's topic. Queued with a per-case lock, so posts keep order.

    If the messenger cannot be reached, the job fails and Procrastinate keeps it. An event
    that would ring the operator goes to email instead, through `send_fallback_email`.
    """
    try:
        deliver_case_event(audit_entry_id)
    except MessengerUnavailableError:
        if notifies_operator(audit_entry_id):
            send_fallback_email.defer(audit_entry_id=audit_entry_id)
        raise


# SMTP failures raise OSError (smtplib.SMTPException is one). Retry them for about 10 minutes.
@app.task(
    name="send_fallback_email",
    retry=RetryStrategy(max_attempts=5, linear_wait=60, retry_exceptions=[OSError]),
)
def send_fallback_email(audit_entry_id: int) -> None:
    """Email one case event to the operator because the chat app could not be reached."""
    email_case_event(audit_entry_id)


@app.task(name="triage_case")
def triage_case(case_id: int) -> None:
    """Triage one case with an agent session. Queue it with `queue_triage`, never directly.

    When the session ends, its slot is free, so the job queues every case still waiting.
    """
    if run_triage(case_id):
        queue_waiting_triages(Case.objects.get(pk=case_id).environment_id)


def queue_waiting_triages(environment_id: int) -> None:
    """Queue triage for every case in the environment that is still waiting for one.

    The queueing lock drops a case whose triage is already queued. Call this outside a
    transaction: a dropped duplicate raises inside the database.
    """
    for case in cases_waiting_for_triage(environment_id):
        try:
            triage_case.configure(
                lock=f"case-triage:{case.pk}", queueing_lock=f"case-triage:{case.pk}"
            ).defer(case_id=case.pk)
        except AlreadyEnqueued:
            continue


def queue_triage(case: Case) -> None:
    """Queue triage for a case that just opened or reopened, inside the caller's transaction.

    The per-case lock runs one triage job per case at a time. The job itself skips a case
    that is no longer `open`, so a duplicate or retried job never starts a second session.
    """
    triage_case.configure(lock=f"case-triage:{case.pk}").defer(case_id=case.pk)


@app.periodic(cron="*/5 * * * *")
@app.task(name="autoclose_resolved_cases", queueing_lock="autoclose_resolved_cases")
def autoclose_resolved_cases(timestamp: int) -> None:
    """Close resolved cases whose autoclose window has ended. The time comes from the clock."""
    closed = close_expired_cases()
    logger.info(f"Autoclose closed {closed} resolved cases")


@app.task(name="sleep_for_spike")
def sleep_for_spike(seconds: float) -> None:
    """Sleep, then finish. The ADR 0006 spike tests use this job and nothing else does."""
    time.sleep(seconds)
