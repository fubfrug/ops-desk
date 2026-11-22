# ADR 0016: Email fallback as its own job, and health metrics read from the database

Status: accepted, 2026-11-22

## Context

Ticket #15 asks for two things. When the bot cannot reach Telegram, notifications go to
email through the deployment's SMTP provider. A Prometheus endpoint exports core health,
Telegram connection state, and each runner's connection state and protocol version, so
Floor Watch can alert with `OpsDeskDown` and `RunnerDisconnected`.

The [spec](../spec.md#reliability) says those two alerts reach the operator by email
without passing through `ops-desk`. Their rules and their email route live in the Floor
Watch infrastructure repo. This repo only exports the metrics they read.

Three processes touch Telegram: the core, the job worker (topic posts), and the bot (long
polls). See [ADR 0015](0015-messaging-seam-and-telegram-topics.md). Only the core serves
HTTP.

## Decision

### Email fallback

- The `post_case_event` job catches `MessengerUnavailableError`. If the event would ring the
  operator (`case.open` on a `page` case, `delivery.rings_operator`), it defers the
  `send_fallback_email` job, then re-raises. The topic post stays failed in the queue, as
  before.
- `send_fallback_email` sends through Django's SMTP backend. It retries `OSError` (which
  covers `smtplib.SMTPException`) up to 5 attempts, about 10 minutes in all.
- Silent posts (comments, transitions, `ticket` openings) are not emailed. Email replaces the
  phone ring, not the topic.
- SMTP comes from environment variables: `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`,
  `EMAIL_HOST_PASSWORD` (a secret), `EMAIL_USE_TLS`, `DEFAULT_FROM_EMAIL`, and
  `FALLBACK_EMAIL_TO` (comma-separated). An empty `FALLBACK_EMAIL_TO` turns the fallback off.
  These are deployment infrastructure, so they are not settings in the settings store.

### Metrics endpoint

- `GET /metrics/` in the core. It is off (404) until `METRICS_TOKEN` is set. Prometheus sends
  the token as a bearer token. A missing or wrong token gets 401 and a `WARNING` log line,
  with no audit entry: a scrape writes nothing, and a misconfigured scraper would add a row
  every 15 seconds.
- Every value is read from Postgres at scrape time. The bot and the worker run in other
  processes, so an in-memory gauge in the core could not see them.
- The core writes the text exposition format itself (`ops_desk/prometheus_text.py`).
  It exports a few gauges built per scrape, so `prometheus_client` would add a dependency
  for no gain.
- The scrape reads runners through the scoping layer as `SystemTimer("metrics")`, which
  reads every environment.

| Metric | Labels | Meaning |
|---|---|---|
| `ops_desk_up` | none | 1 whenever the core answers a scrape |
| `ops_desk_database_up` | none | 1 if the core can query Postgres; other metrics are missing at 0 |
| `ops_desk_chat_connected` | `provider` | 1 if the last poll or post reached the chat app |
| `ops_desk_chat_last_connected_timestamp_seconds` | `provider` | Unix time of the last success |
| `ops_desk_runner_connected` | `environment`, `runner`, `runner_id` | 1 if the runner is online now |
| `ops_desk_runner_protocol_version` | same | Protocol version of the runner's last connect |

- Revoked runners are not exported. A runner counts as connected only when
  `Runner.state()` says online, so a runner silent for three heartbeat intervals reads 0
  even if the core never saw its connection close.
- Chat connection state lives in a `ChatConnection` row per provider. The bot updates it on
  every poll and topic delivery updates it on every post. A database error while recording
  is logged and ignored, so the health signal never stops the bot or fails a delivered post.

### Rules for the Floor Watch repo

These expressions are a suggestion for the infrastructure repo, not code here:

```yaml
- alert: OpsDeskDown
  expr: up{job="ops-desk"} == 0 or ops_desk_database_up == 0
  for: 2m
- alert: RunnerDisconnected
  expr: ops_desk_runner_connected == 0
  for: 5m
```

A chat outage shows as `ops_desk_chat_connected == 0`, or as a stale
`ops_desk_chat_last_connected_timestamp_seconds` when the bot process itself has died.

## Consequences

- `post_case_event` has no retry policy. If a later ticket adds one, a retried page opening
  would email again. Guard the email with the entry ID before adding retries.
- The bot writes one row update per poll (at most one every 50 seconds while idle).
- The topic post for a page opening is lost from Telegram after an outage, as in ADR 0015.
  The email and the case page still hold it.
- `ops_desk_chat_connected` has no sample until the first poll or post, and none at all while
  messaging is off. Alert rules must not use `absent()` on it.

## Alternatives considered

- **Send the email inside `post_case_event`.** Rejected: an SMTP failure would be lost with
  the failed post, and the spec lists the email fallback as its own job.
- **`prometheus_client` with a custom collector.** Rejected for now: one more dependency to
  write five gauges. Switch if the core gains process-local counters or histograms.
- **Export metrics from the bot process.** Rejected: one more scrape target and port, and
  the worker's post failures would still need a shared store.
- **Leave `/metrics/` open like `/health/`.** Rejected: it names environments and runners,
  and the core faces the runner over the internet.
