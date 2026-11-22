# ADR 0006: Use Procrastinate as the job queue

Status: accepted, 2026-11-22. The spike below passed. See [spike results](#spike-results-2026-11-22).

## Context

`ops-desk` runs background jobs: agent sessions, approval deadlines, autoclose, hook dispatch,
and the digest. Several of these jobs carry real risk. An approval deadline job that gets lost,
or that exists for an approval that rolled back, can run an action at the wrong time or never.

Volume is small: tens of jobs an hour for one deployment.

## Decision

Use Procrastinate, a Python task queue that stores jobs in Postgres. Use no separate broker.

Reasons:

- A job can be enqueued in the same transaction as the record it belongs to. Both commit, or
  neither does.
- `lock` runs jobs that share a key one at a time, for example one triage per case.
  `queueing_lock` drops a duplicate job while one is already queued.
- `schedule_at` and `schedule_in` cover approval deadlines. `@app.periodic` covers autoclose
  and the digest.
- Queue state lives in the database the deployment already backs up.

Keep every job definition in one module, so a move to another queue is a contained change.

## What was checked (2026-11-21)

| Question | Finding |
|---|---|
| Maintenance | 10 releases in the past 12 months. Latest is 3.12.0, from 19 November. One maintainer made 8 of the 10 releases, and the docs ask for more maintainers. |
| Python 3.14 | Tested in CI, which covers 3.11 to 3.15. |
| Django 6.1 | Not named anywhere. The docs say each Python version is tested with the latest Django it supports. Unconfirmed. |
| Worker dies mid-job | Workers send a heartbeat every 10 seconds. Jobs on a worker with no heartbeat for 30 seconds count as stalled. Recovery is a periodic task you write that calls `retry_job`. |
| Long jobs | Heartbeats are per worker, so a long job on a live worker is not flagged. There is no per-job timeout. |
| Enqueue inside Django `transaction.atomic()` | The docs show transactional enqueue through a psycopg connection passed to `configure(connection=...)`. Behavior with Django's own transaction is unconfirmed. |

Sources: the [releases page](https://github.com/procrastinate-org/procrastinate/releases), the
[CI workflow](https://github.com/procrastinate-org/procrastinate/blob/main/.github/workflows/ci.yml),
the [Django configuration docs](https://procrastinate.readthedocs.io/en/stable/howto/django/configuration.html),
[retry stalled jobs](https://procrastinate.readthedocs.io/en/stable/howto/production/retry_stalled_jobs.html),
and [external connection](https://procrastinate.readthedocs.io/en/stable/howto/production/external_connection.html).

## Spike before acceptance

Write these as pytest tests on Django 6.1 and Python 3.14 against real Postgres:

1. A job deferred inside `transaction.atomic()` disappears when the transaction rolls back.
2. A job deferred inside `transaction.atomic()` exists after the transaction commits.
3. After a worker is killed mid-job, the stalled-job task finds the job and handles it
   according to the policy below.
4. Two jobs with the same `lock` never run at the same time.

If test 1 or 2 fails and no supported way exists to share Django's transaction, reject this ADR.
Transactional enqueue is the main reason for the choice.

## Spike results (2026-11-22)

All four tests pass on Django 6.1.3, Python 3.14, Procrastinate 3.12.0, and Postgres 18. The
tests are in [`tests/spike/test_procrastinate_spike.py`](../../tests/spike/test_procrastinate_spike.py).
They run real `procrastinate worker` processes against the test database.

| Test | Result |
|---|---|
| 1. Rollback removes the job | Passes. The job is visible inside `transaction.atomic()` and gone after the rollback. |
| 2. Commit keeps the job | Passes. |
| 3. Stalled job after `SIGKILL` | Passes. `recover_stalled_jobs` in [`ops_desk/jobs.py`](../../ops_desk/jobs.py) retries the job, or marks it failed when its task name is in `NEVER_RETRY`. |
| 4. Same `lock` never overlaps | Passes. A control test shows that two jobs without a lock do overlap on the same worker. |

Findings that answer the open questions above:

- **Django's transaction:** no workaround is needed. With `procrastinate.contrib.django`,
  `defer()` in sync code runs on Django's own connection (`DjangoConnector`), so it joins the
  open `transaction.atomic()` block. The spike did not test `defer_async()`. Defer from sync
  code inside the atomic block when the job must share the transaction. Workers use their own
  psycopg connection.
- **Django 6.1:** the contrib app, its migrations, and the worker command work on Django 6.1.3.
- **Stalled-job recovery:** the periodic `retry_stalled_jobs` job runs every minute. It treats a
  job as stalled when its worker has sent no heartbeat for 30 seconds.

## Consequences

- No broker to deploy, secure, or back up.
- Bus-factor risk: if Procrastinate stops being maintained, `ops-desk` migrates. The single job
  module limits that cost.
- Finished jobs must be purged on a schedule so the queue tables do not bloat.
- `ops-desk` owns two things Procrastinate does not give it:
  - **Stalled-job policy per job type.** Retry safe jobs, such as notifications and autoclose
    checks. Never retry a job that sends an action or break-glass command to the runner.
    Mark that job failed, post to the case, and notify an approver.
  - **Time limits for long jobs.** Agent sessions already have a per-case budget. Enforce it in
    `ops-desk`, not in the queue.

## Alternatives considered

- **Celery on Redis.** Congress Tracker already uses it, so it is familiar. Rejected:
  transactional enqueue needs an outbox table, per-case locks need Redis locks, and Redis is one
  more service for every deployment.
- **Django's built-in tasks framework with a database backend.** It offers a standard API, but
  the database backend is younger and has no confirmed equivalent to `lock` and
  `queueing_lock`. Reconsider if Procrastinate fails the spike.
