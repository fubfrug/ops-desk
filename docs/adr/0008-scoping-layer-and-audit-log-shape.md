# ADR 0008: Shape of the scoping layer and the audit log

> **Critical invariants:** every query for environment-owned records goes through
> `ops_desk/tenancy/scoping.py`. Every write calls `ops_desk.audit.log.record` with an actor.
> See [ADR 0005](0005-organization-and-environment-scoping.md).

Status: accepted, 2026-11-22

## Context

Ticket #3 builds the tenancy models, the scoping layer from
[ADR 0005](0005-organization-and-environment-scoping.md), and the append-only audit log.
Every later ticket builds on them, and several of those tickets run in parallel. The ticket
leaves the code shape open.

## Decision

- **One Django app per area, under `ops_desk/`.** `ops_desk.tenancy` (app label `tenancy`)
  holds `Organization`, `Environment`, `EnvironmentRole`, the identities, and the scoping
  layer. `ops_desk.audit` (app label `audit`) holds the audit log. Each app has its own
  migrations, so parallel tickets do not fight over one migration sequence. Later areas
  (cases, settings, runners) get their own app the same way.
- **An identity is any object with `actor_type`, `actor_id`, and `readable_environments()`.**
  `ops_desk.tenancy.identity.Identity` is that protocol. `UserIdentity` is the only one so
  far. Agent sessions, runners, and the system timer each add a small class; the scoping layer
  does not change.
- **The audit log takes an `Actor`, a narrower protocol with only `actor_type` and
  `actor_id`.** An alert source writes cases but never reads through the scoping layer, so it
  is an actor but not an identity. `ActorType` already lists `alert_source` for ticket #4.
- **Scoping relies on a field name.** Every environment-owned model has a foreign key named
  `environment`. `scoped()` filters on it, and `get_in_scope()` raises `Http404` for a
  missing record and an out-of-scope record alike.
- **The JSON API answers 401, the web UI redirects.** `LoginRequiredMiddleware` guards every
  view by default. JSON views use `ops_desk.api_view.api_view`, which opts out of the
  middleware, answers 401 JSON without a session, and turns `Http404` into one fixed 404 JSON
  body.
- **Append-only is a Postgres statement trigger.** It refuses every `UPDATE` and `DELETE` on
  `audit_auditentry`. Check constraints refuse an empty `actor_id`, an unknown `actor_type`,
  and an empty `action`. The `environment` foreign key is `PROTECT`, so an environment with
  audit history cannot be deleted.
- **A user's organization comes from their roles in v1.** ADR 0005 says a user belongs to an
  organization. With one organization and no invitations, a membership table would hold
  nothing the roles do not. Add it with invitations or a second organization.

## Consequences

- `TRUNCATE` is not blocked. Django's test runner empties tables with `TRUNCATE` between
  transactional tests. Only the table owner can truncate, so production must run the app as
  a database role that does not own the tables if that gap matters.
- Every audit entry needs an environment. An event with no known environment (for example, a
  webhook call with an unknown token) cannot be audited as-is.
  [ADR 0010](0010-auditing-refused-unauthenticated-requests.md) decides how to handle it.
- The audit entry time comes from `django.utils.timezone.now`. When the injectable clock lands,
  `record()` should read from it.

## Alternatives considered

- **One `ops_desk` app with a models package.** Rejected: every parallel ticket would add
  `ops_desk/migrations/0002_*.py`, and each merge would need renumbering.
- **A scoping manager on each model (`Case.objects.for_identity(...)`).** Rejected for now:
  a plain function keeps the one scoping layer in one file, which is easier to review.
- **Row-level security in Postgres.** Rejected for v1: it needs the identity passed into each
  database session, and the scoping layer already gives "not found" at one choke point.

## Amendments

### 2026-11-22: background reads and the scoping check

Review found jobs, guards, the ticket store, and the settings store reading
environment-owned records with `Model.objects` directly. Every such read now goes through
`ops_desk/tenancy/scoping.py`:

| Reader | Identity it reads as |
|---|---|
| A view or API call | The logged-in user (`UserIdentity`) |
| An agent's MCP call | The agent session |
| A runner's late reply or merge watch | The runner (`RunnerIdentity`) |
| A queued or periodic job | A `SystemTimer` named after the job, such as `triage` or `post_case_event` |
| Code handed an in-scope record, such as the settings store and the ticket store | `within(queryset, record)`, which keeps the read in that record's environment |

- `SystemTimer` now names any background job, not only periodic ones.
- `ops_desk.cases.scoped_reads.lock_case(identity, case_id)` is the one way to lock a case
  row. A move by an alert source locks the case as the `alert_ingestion` system timer,
  because an alert source is an actor, not an identity.
- The alert source exemption stays: authenticating an alert source and case ingestion read
  without an identity.
- `tests/core/test_scoping_layer_use.py` reads the core's source and fails on a new
  `Model.objects` read of an environment-owned model outside `scoped`, `get_in_scope`, or
  `within`. Writes, identity code, authentication by token, and the alert source path are
  on its short exemption list, each with a reason.
- A read that follows a relation from an in-scope record (`case.later_cases`) is not checked.
  It cannot leave the record's environment.
