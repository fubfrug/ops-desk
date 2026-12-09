# ADR 0024: Events, alerts, and incidents replace cases

Status: accepted, 2026-12-09. Supersedes the comment rule of
[ADR 0012](./0012-case-lifecycle-dedup-and-ticket-store.md#ticket-store-shape) and the
one-topic-one-record inbound rule of
[ADR 0015](./0015-messaging-seam-and-telegram-topics.md#inbound-a-separate-long-poll-process).

## Context

ops-desk calls its central record a **case**, and the glossary lists "incident" as a word to
avoid. "Case" is not an ITIL term. Operators who know ITIL read "incident", "event", "problem",
and "change" with fixed meanings, so a tool that uses its own words, or uses ITIL's words with
other meanings, confuses them.

ops-desk is not an ITIL ticketing system. It should still be ITIL-compatible: where it names a
concept that ITIL defines, it uses the ITIL word with the ITIL meaning.

## Decision

### Three records replace the case

| Term | Meaning | ITIL 4 |
|---|---|---|
| **Event** | A change of state that monitoring or a person detects in the operated environment, such as an Alertmanager alert starting to fire or resolving. | Event: a change of state that matters to a service or configuration item. |
| **Alert** | An event that needs attention. Repeat events with the same fingerprint join the open alert. | Alert: a notification that a threshold was reached, something changed, or a failure occurred. ops-desk keeps it as a record. |
| **Incident** | An unplanned interruption to a service, or a drop in its quality. | Incident: the same definition. |

- ops-desk stores every event. An event is a state change, not a delivery: the delivery
  identity and idempotency rules in
  [ADR 0012](./0012-case-lifecycle-dedup-and-ticket-store.md#dedup-and-idempotency) still
  decide what is new. A resend of a still-firing alert, or a second copy of one delivery, is
  not a new event and stores nothing.
- The triage agent starts work at the alert stage. Its triage decides whether an incident
  exists. An incident that a person declares directly is triaged too.
- The triage agent is the authority to declare an incident. A configured incident rule
  declares one instead when its conditions are defined and met. A person can also declare one.
- Not every alert becomes an incident. A disk at 94% that the agent clears with a runbook stays
  an alert.

### What ops-desk does not adopt yet

- **Priority** as impact × urgency. Severity stays until someone asks for priority. An alert
  takes its severity from its alert source. An incident takes the highest severity of its
  alerts, or the severity that the person who declares it sets.
- **Problem**, **change**, **standard change**, **emergency change**, and **service request**.
  ops-desk does not use these words for anything else. When later slices build these features,
  they use the ITIL words and the ITIL criteria. Each change is classified on its own merits,
  not by the mechanism that runs it. An allowlisted action can qualify as a standard change
  only if it is low risk, well understood, and documented. Break-glass is a session, not a
  change. A change made inside it is often an emergency change. A read-only look is not a
  change.

### One incident links any number of alerts

An incident can follow from several alerts, such as disk full and replication lag on one
database host. An alert belongs to at most one incident. An incident that a person declares
directly may link no alert at all.

### Work that a person starts

The [spec](../spec.md) lets a person open work from the web UI, the CLI, or Telegram with no
monitoring event behind it.

| What the person brings | What ops-desk records |
|---|---|
| A service that is down or degraded | An incident, declared directly |
| An issue they noticed, such as "backups on db-02 look slow" | A manual event that raises an alert. The person is the detector, and the agent triages the alert. |
| Planned work, such as "rotate the certificates on api-gw" | A manual alert, until ops-desk adopts the ITIL service request |

Filing planned work as an alert stretches the word "alert". The service request removes the
stretch when someone asks for it.

### Comments and the merged timeline

Events, alerts, and incidents all take comments. A parent's timeline merges its own entries
with those of its children and their children:

| Record | Its timeline shows |
|---|---|
| Event | Its own entries |
| Alert | Its own entries and those of its events |
| Incident | Its own entries, those of its alerts, and those of their events |

- The merged timeline holds every entry, not only comments: state moves, tool calls, and
  triage results too. The evidence for an incident lives on its alerts.
- Each entry from a child names its source, such as "on alert #12".
- A comment written on a timeline belongs to the record whose page it was written on.
- Only operators and approvers may comment, on any record, as ADR 0012 set for cases. Every
  comment writes an audit entry with its text.

Comments now live in the core, not in the ticket store. This replaces the comment rule in
[ADR 0012](./0012-case-lifecycle-dedup-and-ticket-store.md#ticket-store-shape): the ticket
store mirrors incidents only, so it cannot hold comments on events and alerts.

### Telegram and the ticket store

Alerts are far more frequent than incidents, so a Telegram topic per alert is noisy.

| Record | Telegram | Ticket store |
|---|---|---|
| Event | None | Not mirrored |
| Alert | One shared alerts topic per environment | Not mirrored |
| Incident | One topic per incident | Mirrored with its merged timeline, as a PSA incident record would be |

This replaces the inbound rule in
[ADR 0015](./0015-messaging-seam-and-telegram-topics.md#inbound-a-separate-long-poll-process)
that one topic maps to one record:

- A message in an incident topic is a comment on that incident.
- In the shared alerts topic, a Telegram reply to an alert's post is a comment on that alert.
- A message in the shared alerts topic that replies to no alert post is not stored. The bot
  answers that the person must reply to an alert's post.

### Lifecycle states

The alert keeps the case lifecycle from
[ADR 0012](./0012-case-lifecycle-dedup-and-ticket-store.md) and
[ADR 0013](./0013-clock-reopen-and-autoclose.md), because dedup, triage, and remediation all
happen on the alert:

| From | To |
|---|---|
| `open` | `triaging`, `resolved` |
| `triaging` | `awaiting-human`, `remediating` |
| `awaiting-human` | `resolved` |
| `remediating` | `resolved` |
| `resolved` | `open`, `closed` |
| `closed` | none |

The incident has a short lifecycle of its own:

| From | To |
|---|---|
| `open` | `resolved` |
| `resolved` | `open`, `closed` |
| `closed` | none |

An incident does not resolve on its own when its alerts resolve. A person or the agent
resolves it, because service can stay degraded after the signal clears.

### Event retention

An event that raised or joined an alert lives as long as that alert. An event with a comment
is kept too, so no comment is lost. Any other event is deleted after `event_retention_days`, a
setting with a default of 30.

## Left for the rename plan

These details need decisions, but they belong to the plan for the code rename, not to the
choice of terms:

- What configures "needs attention" for an event, and how an incident rule is written.
- What reopens an incident, whether a resolved incident closes on its own as cases do in
  [ADR 0013](./0013-clock-reopen-and-autoclose.md), and what happens when an alert reopens
  under a resolved or closed incident.
- Telegram mechanics: a reply-to id in the messaging seam, the per-topic job lock, topic
  titles, role checks in the shared alerts topic, and the General topic.
- Units the spec counts in cases: the triage budget, the storm count, retention of alerts and
  incidents, and hook event names such as `case.created`.

## Consequences

- The rename touches models, migrations, URLs, the API, Telegram and email text, metrics, the
  spec, the glossary, and the install guides. Earlier ADRs keep the word "case" as history.
  Read "case" there as "alert" for dedup and triage, and as "incident" for declared outages.
- Declaring an incident changes nothing in the operated environment. The rule that the agent
  cannot approve anything still holds.
- Prometheus and Alertmanager also say "alert". In ops-desk, an Alertmanager alert arrives as an
  event, and ops-desk decides whether it raises an alert. The install guides must say so.

## Alternatives considered

- **Keep "case".** Rejected: it hides the ITIL meaning from the people who run incidents.
- **Every alert is an incident.** Rejected: ITIL says an event may lead to an incident, not that
  it must, and most alerts are not service interruptions.
- **Adopt the full ITIL record model now, priority included.** Rejected: ops-desk is not an
  ITIL ticketing system, and nobody has asked for priority.
