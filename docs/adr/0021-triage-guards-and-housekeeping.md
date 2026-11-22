# ADR 0021: Triage guards and housekeeping jobs

Status: accepted, 2026-11-22

## Context

Ticket #12 bounds what triage can cost and keeps the database bounded. The spec's
[Guards](../spec.md#guards) section asks for at most 2 sessions at once, a token and time
budget per case, one triage per storm, and Sonnet by default, all as settings. Issue #1
confirmed that an overrun stops the session and moves the case to `awaiting-human`.
[ADR 0006](0006-procrastinate-job-queue.md#consequences) leaves two jobs to ops-desk: a
stalled-job policy per job type, and time limits for long jobs. Sessions themselves are in
[ADR 0019](0019-agent-sessions-and-triage.md). The ticket leaves open
where each guard sits, what "wait" means, and what a storm group is.

## Decision

### Concurrency limit

- The limit caps running sessions in the whole deployment, not per environment (amended
  2026-11-22, see below). It is one deployment-wide value, `MAX_CONCURRENT_AGENT_SESSIONS`,
  read from `OPS_DESK_MAX_CONCURRENT_AGENT_SESSIONS` and 2 by default. A running session
  counts until its `expires_at`. After that its token no longer works, so it holds no slot.
- `start_triage` takes one transaction advisory lock on the deployment's slots, counts the
  running sessions in every environment, and starts a session only if a slot is free. Two
  triages never both take the last slot.
- A triage with no free slot leaves its case `open` and ends its job. It does not block a
  worker slot or retry on a timer.
- When a session ends, `triage_case` queues triage again for every `open` case in every
  environment, with a queueing lock per case so a case is queued once. The `sweep_triage`
  job does the same every minute, in case a crashed job never reached that hand-off.

### Budget

- `run_within_budget` (in `ops_desk/agents/session_budget.py`) checks the session every
  5 seconds. Over `case_token_budget` tokens, or past `case_time_budget_minutes` on the
  core's clock, it calls `stop()`.
- The runtime seam gains `wait_for_end(timeout_seconds)` and `tokens_so_far()`. The Claude
  Code adapter counts input and output tokens over the `assistant` events in its
  `stream-json` output, once per message ID. That is the same measure as `tokens_used`.
- A stopped session gets the new state `stopped`. Its result keeps whatever fields the
  agent gave, and `problem` starts with "budget exceeded" and says which budget. The case
  moves to `awaiting-human`, as with every triage in slice 1.

### Storm grouping

- More than `storm_case_threshold` cases opening inside `storm_window_seconds` is a storm.
  A triage is grouped when a storm is under way as the triage starts, or was under way when
  its case opened. The second check keeps a case that waited out a long storm in the group.
- A grouped triage covers every `open` case in the environment. One session runs on the
  first case's MCP endpoint. Its prompt lists the other cases. Every covered case moves to
  `triaging`, gets the same `case.triage_result`, and moves to `awaiting-human`.
- `AgentSession.covered_cases` records the group, the session's own case included. Case
  reads (API and web) list every session that covered the case.
- The session token still reaches only its own case. The agent learns about the other
  cases from the prompt. The evidence tools act on the environment, so the agent needs no
  other case's endpoint.

### Housekeeping

| Job | Schedule | What it does |
|---|---|---|
| `purge_agent_transcripts` | daily | Empties the transcript of each session that ended more than `transcript_retention_days` ago. Keeps the row, the result, the case, and the audit log. Writes one audit entry per environment, with the `transcript_purge` system timer as the actor. |
| `purge_finished_jobs` | daily | Deletes queue jobs, failed ones included, that finished more than 30 days ago. The audit log is the record, not the queue. |
| `sweep_triage` | every minute | Ends each running session more than 5 minutes past `expires_at` as `failed` ("lost"), moves its cases to `awaiting-human`, then queues waiting cases. |
| `retry_stalled_jobs` | every minute | Applies `STALLED_JOB_POLICY`. |

- `STALLED_JOB_POLICY` in `ops_desk/jobs.py` names a policy, `retry` or `never-retry`, for
  every job type. Every slice 1 type is `retry`. A type missing from the table is treated
  as `never-retry`, and a test fails until the type is added, so slice 3 cannot forget.
- Besides stalled-job recovery, two job types retry their own failures:

  | Job | Retries on | Backoff |
  |---|---|---|
  | `post_case_event` | `MessengerUnavailableError` | 10 attempts, 2, 4, 8, ... seconds (about 34 minutes). Added 2026-11-22. |
  | `send_fallback_email` | `OSError` | 5 attempts, 60 seconds apart, growing linearly |

  `post_case_event` keeps its per-case `ordered` lock while it waits, so later posts for the
  case wait too. It sends the fallback email only on its first failure.
- `finish_triage` locks the session and does nothing if it already ended, so the triage job
  and the sweep can both reach a session at the end of its budget.

### The worker image

`docker/core.Dockerfile` copies Claude Code's native binary, version 2.1.323 (the npm
`stable` tag on 2026-11-22), from a `node:22-slim` build stage. Node does not ship in the
final image. The core and the worker share the image, so the core carries the binary too.

## Consequences

- At most `MAX_CONCURRENT_AGENT_SESSIONS` worker slots are busy with sessions. A waiting
  case starts within about a minute of a free slot, even if a hand-off is lost.
- A storm of N cases costs one session per batch instead of N.
- A crashed triage job leaves its case `triaging` for up to the time budget plus 5 minutes.
- The image grows by about 360 MB. A separate worker image can come later if that matters.
- The budget counts input and output tokens only, not cache reads, as `tokens_used` does.

## Alternatives considered

- **Retry a waiting triage on a timer (`RetryStrategy` or `schedule_in`).** Rejected: it
  delays every waiting case by the timer, and it needs a retry bound that a long storm could
  pass.
- **Hold the job until a slot frees.** Rejected: it blocks a worker slot for nothing.
- **A storm group of only the cases inside the window.** Rejected: a case that waited out a
  long group session would then get its own session after the window passed.
- **A per-environment concurrency limit.** The first version of this ADR counted sessions
  per environment. Issue #12 says at most 2 sessions run at once, so the amendment below
  replaced it.

## Amendments

### 2026-11-22: the concurrency limit is deployment-wide

Issue #12: "At most 2 agent sessions run at once." The first version counted sessions per
environment, so two environments could run four.

- `free_session_slots` counts running sessions in every environment.
- The limit stays the `max_concurrent_agent_sessions` setting, read from the environment of
  the case being triaged (superseded by the next amendment), because settings are per environment and organization-level
  settings are out of slice 1. With the default of 2 everywhere, the deployment runs at most
  2 sessions. A smaller value in one environment holds that environment's triages back
  sooner; it never lets another environment run more.
- One advisory lock (`agent-session-slots`) guards the count for the whole deployment.
- A freed slot queues waiting cases in every environment.
- A deployment-level setting was the alternative. It was not taken because the settings
  store has no deployment scope, and adding one is a larger change than this fix.

### 2026-11-22: the concurrency limit is one deployment-wide value

The amendment above counted every environment's sessions but read the limit from the triaged
case's environment, so the cap changed with the case. A follow-up review flagged this.

- The limit is the Django setting `MAX_CONCURRENT_AGENT_SESSIONS`, read once at startup from
  the `OPS_DESK_MAX_CONCURRENT_AGENT_SESSIONS` environment variable. It defaults to 2, as
  issue #12 asks. A value below 1 stops startup with `ImproperlyConfigured`.
- The per-environment `max_concurrent_agent_sessions` setting is gone from the registry.
  Migration `settings_store/0002` deletes its stored values. A pin file that still pins the
  key stops startup as an unknown setting, so the operator sees the change.
- Changing the limit means changing the variable and restarting the worker, where triage
  runs.

### 2026-11-22: grouped cases point at the lead case's evidence

A storm session's MCP endpoint is the lead case's, so its tool calls show only there. When
the session starts, the agent session now comments on every other covered case with the
lead case's number and page link. The comment reaches each case's topic like any comment.
Copying the tool call records onto every case was rejected: it duplicates evidence rows
for no new information.
