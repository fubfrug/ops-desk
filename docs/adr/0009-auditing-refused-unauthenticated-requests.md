# ADR 0009: Auditing refused requests that prove no identity

> **Critical invariants:** every audit entry names an actor. Every query for
> environment-owned records goes through `ops_desk/tenancy/scoping.py`. See
> [ADR 0008](0008-scoping-layer-and-audit-log-shape.md).

Status: accepted, 2026-11-22

## Context

Ticket #4 requires that a webhook call with a missing or wrong bearer token gets 401 and an
audit entry. [ADR 0008](0008-scoping-layer-and-audit-log-shape.md) made
`AuditEntry.environment` required. A refused call proves no alert source, so it has no
environment to name, and no actor from the four in the spec.

## Decision

- **A new actor type, `unauthenticated`.** Its actor ID is the client address
  (`REMOTE_ADDR`), or `unknown` when the server gives none. The request is still the actor;
  it just proved no identity.
- **`AuditEntry.environment` may be empty, but only for that actor type.** A database check
  constraint (`audit_environment_only_missing_for_unauthenticated`) refuses an empty
  environment for every other actor. A user, agent session, runner, timer, or alert source
  entry must still name its environment.
- **A separate write function.** `ops_desk.audit.log.record_refused_request` writes these
  entries. `record()` still requires an `Environment`, so normal writes cannot pass `None` by
  mistake.
- **Nobody reads these entries through the scoping layer.** `scoped()` filters on
  `environment__in`, so an entry with no environment matches no identity. The API and web UI
  never show them.
- **The offered token is never stored or logged.** The entry payload holds only the reason
  (`missing token` or `unknown token`) and the path. The webhook also writes a `WARNING`
  log line with the same facts.

## Consequences

- An operator reads refusals from the application log or from the database today. A later
  organization-level view (for an organization admin) can show them without a schema change.
- Each refused call writes one row, so a flood of bad calls grows the audit table. The core
  sits on the tailnet in v1, which limits who can send them. Add rate limiting before the core
  faces the public internet.
- Adding the actor type changed the `audit_actor_type_is_known` check constraint, through
  migration `audit/0003`.

## Alternatives considered

- **Log line only, no audit entry.** Rejected: the ticket asks for an audit entry, and a log
  line is not append-only evidence.
- **Put the environment in the webhook URL and audit against it.** Rejected: an attacker could
  write refusal entries into any environment's history, and a URL naming no real environment
  still has nowhere to go.
- **Make the environment optional for every entry.** Rejected: it would let any write skip
  scoping by mistake. The check constraint keeps the exception to one actor type.
