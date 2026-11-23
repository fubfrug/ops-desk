# ADR 0023: First-run setup commands act as a `command_line` actor

Status: accepted, 2026-11-22

## Context

Issue #17 asks for management commands that set up a fresh install without the Django admin:
an organization, an environment, a user with a role, a runner enrollment token, and a listing.
[ADR 0008](0008-scoping-layer-and-audit-log-shape.md) requires every write to name an actor
in the audit log. Nobody signs in at a shell on the core host, so no existing actor fits:
`system_timer` names a background job, and a user would claim a sign-in that never happened.
`EnrollmentToken.created_by` required a user.

## Decision

- **A new actor type, `command_line`.** `ops_desk.tenancy.identity.CommandLine(command)` is
  an identity whose ID is the command name, such as `grant_role`. It may read every
  environment, because shell access to the core host already grants everything. Audit
  migration `0006` adds the type to the check constraint.
- **The tenancy writes live in `ops_desk/tenancy/provisioning.py`.** `create_environment`,
  `create_user`, and `grant_role` take an actor and audit their change (`environment.create`,
  `user.create`, `environment.role_grant`). A call that changes nothing writes no entry.
- **Creating a user is audited in the environment the user joins first.** A user belongs to
  no environment, but an audit entry needs one. `grant_role` creates a new user and grants
  the role in one transaction, so the `user.create` entry sits next to the role grant.
- **Creating an organization is logged, not audited.** An audit entry needs an environment,
  and a new organization has none. The first environment's `environment.create` entry names
  the organization.
- **Each command is idempotent where it can be.** An existing organization, environment, or
  user is reported and reused, and the command exits 0. `grant_role` sets the one role a user
  holds in an environment, replacing a different one. A token is new on every run.
- **A password is never a command-line argument.** `grant_role` reads a new user's password
  from a terminal prompt (asked twice) or from the first line of stdin with
  `--password-stdin`. An existing user keeps their password.
- **`EnrollmentToken.created_by` is optional.** A token made by
  `create_enrollment_token` has no user; its audit entry names the command.
- **`create_alert_source` now audits** `alert_source.create` with the same actor.
- **Every command ends with one `Next:` line**, so an operator or an agent knows what to run
  next. `setup` runs the first four commands in order and keeps only the last `Next:` line.

## Consequences

- The audit page can show `command_line:grant_role` entries. Anyone with shell access can
  write them; the audit log records what the shell did, not which person held the shell.
- An organization with no environment leaves no audit trace beyond the log line.

## Alternatives considered

- **Reuse `SystemTimer("setup")`.** Rejected: it would read as a background job in the audit
  log, which hides that a person acted.
- **Require `--as-user` naming an existing user.** Rejected: the first user does not exist
  yet, and the entry would claim a sign-in that did not happen.
- **Audit organization creation in a placeholder environment.** Rejected: it invents a record
  only to satisfy a constraint.
