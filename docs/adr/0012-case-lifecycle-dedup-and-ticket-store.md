# ADR 0012: Case lifecycle table, dedup identity, and the ticket store shape

Status: accepted, 2026-11-22. Partly superseded by
[ADR 0024](./0024-events-alerts-and-incidents-replace-cases.md).

## Context

Ticket #6 adds the case state machine, dedup of repeat alerts, webhook idempotency, and the
ticket store seam from [ADR 0003](./0003-adapter-seams.md). The [spec](../spec.md#lifecycle)
gives the lifecycle as a chain:
`open` → `triaging` → `awaiting-human` or `remediating` → `resolved` → `closed`. It does not
say how a person resolves a case before triage runs, what makes two webhook deliveries "the
same", or where comments live.

## Decision

### Transition table

`ops_desk/cases/lifecycle.py` holds the table. A move not in it is refused.

| From | To |
|---|---|
| `open` | `triaging`, `resolved` |
| `triaging` | `awaiting-human`, `remediating` |
| `awaiting-human` | `resolved` |
| `remediating` | `resolved` |
| `resolved` | `open`, `closed` |
| `closed` | none |

[ADR 0013](./0013-clock-reopen-and-autoclose.md#reopen-move) added `resolved` → `open`.

`open` → `resolved` is the one move beyond the spec chain. It lets an operator resolve a false
alarm, or any case in slice 1 before the agent ticket lands. A case in `triaging` cannot be
resolved, because an agent session may be running on it; the budget guard moves a stuck
triage to `awaiting-human`, which can be resolved. Nothing in slice 1 moves a case to
`remediating`.

Only operators and approvers may comment or resolve. Viewers get 403. Every move writes a
`case.transition` audit entry with `{"from", "to"}`.

### Dedup and idempotency

- A firing alert lands on the newest case in its environment with the same fingerprint that is
  not `closed`. That includes a `resolved` case: it gets a repeat comment, and
  [ADR 0013](./0013-clock-reopen-and-autoclose.md#the-window) reopens it inside the autoclose
  window.
- A delivery's identity is the environment, Alertmanager's `fingerprint`, `startsAt`, and
  whether the alert is firing or resolved. `ReceivedAlert` stores each identity with a unique
  constraint. A second delivery with the same identity changes nothing.
- Alertmanager resends a still-firing alert every `repeat_interval` with the same `startsAt`.
  Those resends are not repeat firings and do not raise the count. A repeat firing is a new
  `startsAt` for the same fingerprint.
- Ingestion takes a Postgres advisory transaction lock on environment plus fingerprint, so two
  concurrent deliveries for one fingerprint cannot both open a case.
- The webhook now requires `fingerprint` and `startsAt` on every alert and answers 400 without
  them. Real Alertmanager always sends both.

### Ticket store shape

`ops_desk/tickets/seam.py` defines `TicketStore` with four methods: `mirror(case)` for title,
status, and severity, `add_comment`, `comments`, and `ticket`. The built-in adapter keeps a
`Ticket` row per case and a `Comment` table in the `tickets` app.

- The case stays the source of truth for title, state, and severity. The ticket is a copy, as
  a PSA ticket would be.
- Superseded by [ADR 0024](./0024-events-alerts-and-incidents-replace-cases.md#comments-and-the-merged-timeline):
  comments live in the core, and the ticket store mirrors incidents only. The first version
  read: comments live only in the ticket store. The timeline reads comments from the store
  and state changes from the audit log.
- Every comment also writes a `case.comment` audit entry with its text. The audit log never
  goes through the seam.

## Consequences

- A second ticket store adapter implements four methods and replaces `ticket_store()`.
- The built-in store duplicates three case fields. That is the cost of a uniform seam.
- A comment that a PSA user adds on their side does not reach ops-desk. Syncing back waits for
  a real PSA adapter.

## Alternatives considered

- **Strict spec chain with no `open` → `resolved`.** Rejected: an operator could not close a
  false alarm, and slice 1 has no triage to move a case forward.
- **Idempotency on the case fingerprint plus `startsAt`.** Rejected: two alerts with different
  labels but the same name, host, and service would collapse into one event.
- **Built-in store writes straight to the case row.** Rejected: the seam would do nothing for
  the built-in adapter, so nothing would prove that callers go through it.
