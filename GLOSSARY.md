# ops-desk

ops-desk turns events from monitoring into alerts and incidents, triages alerts with an
agent, and acts on the operated environment only through a runner that holds every
credential. This glossary holds the terms the install guides and the code share. The
[spec's glossary](docs/spec.md#glossary) holds the rest, such as triage outcomes and
break-glass. Record names follow ITIL 4
([ADR 0024](docs/adr/0024-events-alerts-and-incidents-replace-cases.md)).

## Language

### Deployables

**Core**:
The service that holds events, alerts, incidents, triage, approvals, messaging, and the
audit log. It never holds a credential for the operated environment.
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
A unit of operated infrastructure inside an organization, such as `production`. Every event,
alert, incident, runner, alert source, and audit entry belongs to exactly one environment.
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
A sender of events, such as Alertmanager, with its own bearer token, in one environment.
_Avoid_: integration, webhook

### Records

**Event**:
A change of state that monitoring or a person detects in the operated environment, such as
an alert from an alert source starting to fire or resolving.
_Avoid_: signal, notification, occurrence

**Fingerprint**:
The key that groups repeat events: the alert name, host, and service. An event with the
fingerprint of an alert that is not closed belongs to that alert.
_Avoid_: dedup key, hash

**Alert**:
An event that an alert rule says needs attention, and the record that gathers the events that
repeat it.
_Avoid_: case, ticket, alarm

**Incident**:
An unplanned interruption to a service, or a drop in its quality, declared by the triage
agent, by an incident rule, or by a person.
_Avoid_: case, outage, ticket

**Ticket**:
The copy of an incident that a ticket store keeps, such as a record in a PSA system.
_Avoid_: case

**Timeline**:
The time-ordered entries of an event, alert, or incident, including those of the records it
holds.
_Avoid_: history, activity feed, log

### Rules and messaging

Rules are conditions that each environment writes for itself
([ADR 0025](docs/adr/0025-rules-in-cel.md)).

**Alert rule**:
A rule that decides whether an event raises an alert. An event that matches no alert rule is
stored and goes no further.
_Avoid_: filter, matcher, alerting rule (Prometheus's term)

**Incident rule**:
A rule that declares an incident when an alert matches it, without waiting for the triage
agent.
_Avoid_: escalation rule, auto-incident

**Notification rule**:
A rule that decides whether a change to an event, alert, or incident is posted, and whether
the post rings a phone.
_Avoid_: alerting policy, routing rule

**Trigger**:
What starts a hook: something that happens to a record, such as an alert that resolved.
_Avoid_: event (for hooks), hook event

**Conversation**:
A place in a messaging app where the core posts, such as a Telegram forum topic or a Slack
channel.
_Avoid_: topic (except for Telegram itself), channel, room

### Audit and settings

**Audit entry**:
One append-only record of a write: who did it (the actor), in which environment, and what
changed.
_Avoid_: log line, event

**Pin**:
A setting fixed by the pin file. The settings page shows a pinned setting as read-only.
_Avoid_: override, lock
