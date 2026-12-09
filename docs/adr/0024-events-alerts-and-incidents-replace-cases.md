# ADR 0024: Events, alerts, and incidents replace cases

Status: accepted, 2026-12-09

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
| **Event** | Anything detected in the operated environment, such as one Alertmanager delivery, firing or resolved. | Event: a change of state that matters to a service or configuration item. |
| **Alert** | An event that needs attention. Repeat events with the same fingerprint join the open alert. | Alert: a notification that a threshold was reached, something changed, or a failure occurred. ops-desk keeps it as a record. |
| **Incident** | An unplanned interruption to a service, or a drop in its quality. | Incident: the same definition. |

- ops-desk stores every event.
- The triage agent starts work at the alert stage. Its triage decides whether an incident
  exists.
- The triage agent is the authority to declare an incident. A configured incident rule
  declares one instead when its conditions are defined and met. A person can also declare one.
- Not every alert becomes an incident. A disk at 94% that the agent clears with a runbook stays
  an alert.

### What ops-desk does not adopt yet

- **Priority** as impact × urgency. Severity stays until someone asks for priority.
- **Problem**, **change**, **standard change**, **emergency change**, and **service request**.
  ops-desk does not use these words for anything else. When later slices build these features,
  they use the ITIL words: an allowlisted action that runs on timeout is a standard change, and
  break-glass is an emergency change.

### One incident links one or more alerts

An incident can follow from several alerts, such as disk full and replication lag on one
database host. An incident links one or more alerts. An alert belongs to at most one incident.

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
