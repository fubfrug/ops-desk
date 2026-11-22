# ADR 0013: Injectable clock, reopen, link after close, and autoclose

Status: accepted, 2026-11-22

## Context

Ticket #7 adds recurrence. The [spec](../spec.md#lifecycle) says a resolved case closes on its
own after a window (a setting, default 7 days), and a firing inside the window reopens the
same case. Issue #1 adds that an alert after close opens a new case linked to the old one,
and that a reopened case goes back to `open`. The spec also requires every audit entry to
name an actor, and the test seams in issue #1 require an injectable clock. None of these
existed after ticket #6.

## Decision

### One clock

`ops_desk/clock.py` is the only place the core reads the time. Code calls `clock.now()`, and
model fields use `default=clock.now`. Tests swap the source with `clock.time_source(...)`;
the `clock` fixture in `tests/conftest.py` does this with a `FakeClock` that moves only when a
test calls `advance`. The module holds one function reference, not a class or a setting.

### Reopen move

The transition table gains `resolved` → `open`. A reopened case is triaged again with its
history (issue #1). Only alert ingestion takes this move in slice 1; there is no operator
reopen button.

| From | To |
|---|---|
| `resolved` | `open`, `closed` |

The rest of the table in [ADR 0012](./0012-case-lifecycle-dedup-and-ticket-store.md) is
unchanged.

### The window

- `Case.resolved_at` records the last move to `resolved`. The window runs from there for
  `autoclose_window_days` days, read per environment through the settings store.
- The window is half-open. A firing one second before the end reopens the case. At the end
  exactly, the case is due to close.
- A firing on a resolved case whose window has ended, before the periodic job has closed it,
  closes the case on the spot as the `autoclose` system timer. The firing then opens a new
  linked case. So the result never depends on when the job last ran.

### Link after close

`Case.earlier_case` points at the most recently opened closed case with the same fingerprint
in the same environment. The reverse relation is `later_cases`. The case API returns
`earlier_case` (an ID or null) and `later_cases` (IDs, oldest first). The case page links
both. The `case.open` audit payload carries `earlier_case`.

### System timer and the autoclose job

- `SystemTimer(job=...)` in `ops_desk/tenancy/identity.py` is the system-timer identity. Its
  actor ID is the job name, so autoclose audits as `system_timer:autoclose`. It may read every
  environment, because its jobs sweep all of them, and it reads cases through the scoping
  layer like any other identity.
- `autoclose_resolved_cases` in `ops_desk/jobs.py` runs every 5 minutes. It locks each
  resolved case, checks the window again under the lock, and closes it. A case closes at most
  5 minutes late; the on-the-spot close above covers a firing in that gap.
- `compose.yaml` gains a `worker` service, because periodic jobs run only in a worker.

## Consequences

- A test controls time for the whole core, including audit and comment timestamps, with one
  fixture.
- The migrations reference `ops_desk.clock.now`. Renaming that function needs a migration.
- Autoclose reads the window setting once per resolved case. That is fine at slice 1 volume.
  Group by environment if the resolved backlog grows large.
- Reopen does not yet queue triage. The triage ticket adds that next to the `resolved` →
  `open` move in `ops_desk/cases/ingestion.py`.

## Alternatives considered

- **Derive the resolve time from the audit log.** Rejected: autoclose would query the audit
  table for every resolved case, and the window would depend on audit payload shape.
- **Leave an expired resolved case for the job and reopen it anyway.** Rejected: the outcome of
  a firing would depend on job timing.
- **Monkeypatch `django.utils.timezone.now` in tests.** Rejected: it patches every caller,
  including Django and Procrastinate, and is not the agreed seam.
