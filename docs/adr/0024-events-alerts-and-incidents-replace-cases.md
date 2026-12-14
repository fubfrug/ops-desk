# ADR 0024: Events, alerts, and incidents replace cases

Status: accepted, 2026-12-09. Amended 2026-12-14 with the decisions of the
[rename plan](https://github.com/fubfrug/ops-desk/issues/23), see
[Amendments](#amendments-2026-12-14). Supersedes the comment rule of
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
| **Alert** | An event that needs attention, as an [alert rule](./0025-rules-in-cel.md#alert-rules) decides. Repeat events with the same fingerprint join the alert while it is not closed. | Alert: a notification that a threshold was reached, something changed, or a failure occurred. ops-desk keeps it as a record. |
| **Incident** | An unplanned interruption to a service, or a drop in its quality. | Incident: the same definition. |

- ops-desk stores every event. An event is a state change, not a delivery: the delivery
  identity and idempotency rules in
  [ADR 0012](./0012-case-lifecycle-dedup-and-ticket-store.md#dedup-and-idempotency) still
  decide what is new. A resend of a still-firing alert, or a second copy of one delivery, is
  not a new event and stores nothing.
- Each firing is its own event (amended 2026-12-14). The event console and the alert page group
  events by fingerprint, and show how many times the event fired and when. A repeat firing
  adds no comment to the alert.
- The triage agent starts work at the alert stage. Its triage decides whether an incident
  exists. An incident that a person declares directly is triaged too.
- The triage agent has the authority to declare an incident. A configured
  [incident rule](./0025-rules-in-cel.md#incident-rules) declares one instead when its
  conditions are defined and met. A person can also declare one.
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
database host. An incident that a person declares directly may link no alert at all.

An alert links to at most one incident at a time that is not closed (amended 2026-12-14; the
first version said one incident ever). A closed incident keeps its alerts and never changes
after closing, so the same alert can later link to a new incident.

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
- Each entry from a child names its source, such as "on ALR-0000000012".
- A comment written on a timeline belongs to the record whose page it was written on.
- Only operators and approvers may comment, on any record, as ADR 0012 set for cases. Every
  comment writes an audit entry with its text.

Comments now live in the core, not in the ticket store. This replaces the comment rule in
[ADR 0012](./0012-case-lifecycle-dedup-and-ticket-store.md#ticket-store-shape): the ticket
store mirrors incidents only, so it cannot hold comments on events and alerts.

### Messaging and the ticket store

Alerts are far more frequent than incidents, so a conversation per alert is noisy. A
**conversation** is a place in a messaging app where the core posts, such as a Telegram forum
topic or a Slack channel. Telegram and Slack are examples of adapters: this section names no
platform feature beyond the seam below (amended 2026-12-14; the first version said Telegram
topics).

| Record | Messaging | Ticket store |
|---|---|---|
| Event | None, unless a [notification rule](./0025-rules-in-cel.md#notification-rules) posts it to the alerts conversation | Not mirrored |
| Alert | One shared alerts conversation per environment | Not mirrored |
| Incident | One conversation per incident, titled such as `INC-0000031 [prod] <title>` | Mirrored with its merged timeline, as a PSA incident record would be |

The messaging seam has three calls:

| Call | Does |
|---|---|
| `open_conversation(title, environment)` | Opens a place to post and returns its id |
| `post(conversation, text, notify, reply_to=None)` | Posts and returns the message id. An adapter that cannot reply ignores `reply_to`. |
| `receive()` | Returns incoming messages: conversation, sender, text, and the id of the message they reply to |

Editing posts, renaming conversations, buttons, and formatting wait for platform-specific
work.

Outbound:

- An alert posts once when it is raised, such as `ALR-0000000142 [prod] PostgresDown on db-3`.
  Its later state changes, triage results, and comments post as replies to that first post.
  Repeat firings post nothing.
- When an alert joins an incident, one reply says so, and the alert's later entries go to the
  incident's conversation.
- An incident's conversation carries its merged timeline.
- One job lock per conversation keeps each conversation's posts in order.
- Notification rules decide which posts ring a phone, and whether a change posts at all.

Inbound, which replaces the rule in
[ADR 0015](./0015-messaging-seam-and-telegram-topics.md#inbound-a-separate-long-poll-process)
that one topic maps to one record:

- A message in an incident's conversation is a comment on that incident.
- In the alerts conversation, a reply to an alert's post, or to a posted event, is a comment on
  that record.
- A message in the alerts conversation that replies to no such post is not stored. The bot
  answers that the person must reply to an alert's post.
- Role checks match the web UI. A record the person may not read gets no reply, as
  ADR 0015 sets.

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

Who moves an incident (amended 2026-12-14; the first version said an incident never resolves
on its own):

| Move | Who or what |
|---|---|
| `open` to `resolved` | A person. The agent, if `agent_can_resolve_incidents` is on. The core, if `incident_auto_resolve` is on and every linked alert has resolved. |
| `resolved` to `open` | A person or the agent, inside the window. A reopened alert, as below. The incident is triaged again, with its history. |
| `resolved` to `closed` | The autoclose job when the window ends. A person before then, if `incident_allow_early_close` is on. |
| `closed` to anything | Nobody. A new problem is a new incident, linked to the old one as earlier. |

The window, the close on the spot, and the autoclose job work as
[ADR 0013](./0013-clock-reopen-and-autoclose.md) sets them for alerts. Each setting belongs to an
environment:

| Setting | Default | Effect |
|---|---|---|
| `incident_autoclose_window_days` | `7` | How long a resolved incident stays resolved before it closes. The settings store refuses any change that makes it shorter than `autoclose_window_days`. |
| `incident_auto_resolve` | on | On: when every linked alert has resolved, the core resolves the incident, and the timeline says why. Off: the desk marks the incident "all alerts resolved" and waits. The core never resolves an incident with no alerts. |
| `agent_can_resolve_incidents` | off | Whether the agent may resolve an incident. Resolving claims that service is back, so by default a person does it. The agent can always reopen and declare. |
| `incident_allow_early_close` | off | Whether a person may close a resolved incident before its window ends. The agent never closes early. |

### An alert that comes back

Closing an incident also closes its linked alerts that are resolved. A linked alert that is
still firing when its incident closes stays open, loses the link, and is triaged again.

| The alert comes back | Its incident is | What happens |
|---|---|---|
| It reopens | `open` | Nothing more. It stays linked. |
| It reopens | `resolved` | The incident reopens too, and is triaged again with its history. |
| A new alert with the same fingerprint | `resolved`, matched by the same incident rule | The resolved incident reopens and links the new alert. |
| A new alert with the same fingerprint | `closed` | It is triaged as new. An incident declared for it is new, linked to the closed one as earlier. |

### Event retention

An event that raised or joined an alert lives as long as that alert, so the alert keeps its
firing history. An event with a comment is kept too, so no comment is lost. Any other event is deleted after `event_retention_days`, a
setting with a default of 30.

### How ids appear

Each kind of record has a prefix and a fixed width, padded with zeros so ids sort correctly as
text. The database keeps the plain number (added 2026-12-14).

| Record | Format | Example | Room |
|---|---|---|---|
| Incident | `INC-` and 7 digits | `INC-0000031` | 9,999,999 |
| Alert | `ALR-` and 10 digits | `ALR-0000000142` | 9,999,999,999 |
| Event | `EVT-` and 8 characters of Crockford base 32 | `EVT-00XSNJG0` | about 1.1 trillion |

- Events reach billions, so their id is the number written in Crockford base 32, which leaves
  out `I`, `L`, `O`, and `U`. Its digits sort before its letters, so padded codes sort
  correctly too.
- Each kind has one sequence across all environments.
- Search accepts an id with or without the zeros, so `INC-31` finds `INC-0000031`. Telegram
  topics from release `0.1.0` keep their `#142` titles, and a search for `#142` finds
  `ALR-0000000142`.

## Settled in the rename plan

This ADR first left these details to the [rename plan](https://github.com/fubfrug/ops-desk/issues/23).
They are now settled:

| Detail | Where |
|---|---|
| What makes an event need attention, and how an incident rule is written | [ADR 0025](./0025-rules-in-cel.md) |
| Incident reopen and autoclose, and an alert that reopens under an incident | [Lifecycle states](#lifecycle-states) and [An alert that comes back](#an-alert-that-comes-back) |
| Messaging mechanics | [Messaging and the ticket store](#messaging-and-the-ticket-store) and [notification rules](./0025-rules-in-cel.md#notification-rules) |
| Units the spec counts in cases, and hook names | The [spec](../spec.md): [Guards](../spec.md#guards), [Retention](../spec.md#retention), and [Hooks](../spec.md#hooks) |
| How ids appear | [How ids appear](#how-ids-appear) |

## Consequences

- The rename touches models, migrations, URLs, the API, Telegram and email text, metrics, the
  spec, the glossary, and the install guides. Earlier ADRs keep the word "case" as history.
  Read "case" there as "alert" for dedup and triage, and as "incident" for declared outages.
- Declaring an incident changes nothing in the operated environment. The rule that the agent
  cannot approve anything still holds.
- Prometheus and Alertmanager also say "alert". In ops-desk, an Alertmanager alert arrives as an
  event, and an alert rule decides whether it raises an alert. The install guides must say so.

## Alternatives considered

- **Keep "case".** Rejected: it hides the ITIL meaning from the people who run incidents.
- **Every alert is an incident.** Rejected: ITIL says an event may lead to an incident, not that
  it must, and most alerts are not service interruptions.
- **Adopt the full ITIL record model now, priority included.** Rejected: ops-desk is not an
  ITIL ticketing system, and nobody has asked for priority.

## Amendments 2026-12-14

The [rename plan](https://github.com/fubfrug/ops-desk/issues/23) changed these parts of the
first version:

- "The triage agent is the authority" became "has the authority", because a rule or a person can
  also declare an incident.
- Each firing is its own event, and events show grouped by fingerprint.
- An alert links to one incident at a time that is not closed, instead of one incident ever.
- An incident can resolve on its own when its alerts resolve, if `incident_auto_resolve` is on.
  The first version said it never does. Three more settings control who resolves and closes it.
- The Telegram section became platform-neutral messaging, with a three-call seam.
- The sections on an alert that comes back, and on how ids appear, are new.
