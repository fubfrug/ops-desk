# ops-desk

ops-desk turns monitoring alerts into cases, triages them with an agent, and acts on the
operated environment only through a runner that holds every credential. This glossary holds
the terms the install guides and the code share. The [spec's glossary](docs/spec.md#glossary)
holds the rest, such as triage outcomes and break-glass.

## Language

### Deployables

**Core**:
The service that holds cases, triage, approvals, messaging, and the audit log. It never holds
a credential for the operated environment.
_Avoid_: server, backend, hub

**Runner**:
The process inside the operated environment that holds every credential and runs every tool
call against that environment. It connects out to the core and never imports the core's code
([ADR 0004](docs/adr/0004-runner-trust-model.md)).
_Avoid_: agent, worker, collector

**Release**:
A `vMAJOR.MINOR.PATCH` tag, such as `v0.1.0`, and the core and runner images published from
it under the same version without the `v`.
_Avoid_: build, deploy

### Tenancy

**Organization**:
The top tenant: one company, one client of a managed service provider, or one operator.
_Avoid_: tenant, account, customer

**Environment**:
A unit of operated infrastructure inside an organization, such as `production`. Every case,
runner, alert source, and audit entry belongs to exactly one environment.
_Avoid_: site, cluster, project

**Role**:
What a user may do in one environment: `viewer`, `operator`, or `approver`. A user holds at
most one role in each environment.
_Avoid_: permission, group

### Setup

**Setup command**:
A `manage.py` command that an operator runs on the core host to set up an install without the
Django admin, such as `setup`, `grant_role`, or `create_enrollment_token`. Each one ends with
a `Next:` line ([ADR 0023](docs/adr/0023-first-run-setup-commands-and-the-command-line-actor.md)).
_Avoid_: management command (for these commands), init script

**Command-line actor**:
The audit actor of a setup command, `command_line:<command name>`. It records what a shell on
the core host did, not which person held the shell.
_Avoid_: system user, admin user

**Enrollment token**:
A one-time secret that lets one runner join one environment. It works once and expires after
one hour.
_Avoid_: registration key, join token

**Alert source**:
A sender of alerts, such as Alertmanager, with its own bearer token, in one environment.
_Avoid_: integration, webhook

### Records

**Case**:
The core's record of one incident or task. An alert from an alert source opens a case, or
updates the open case with the same fingerprint.
_Avoid_: ticket (a ticket is the view people see), incident

**Audit entry**:
One append-only record of a write: who did it (the actor), in which environment, and what
changed.
_Avoid_: log line, event

**Pin**:
A setting fixed by the pin file. The settings page shows a pinned setting as read-only.
_Avoid_: override, lock
