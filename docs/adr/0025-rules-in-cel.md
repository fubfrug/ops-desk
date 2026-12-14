# ADR 0025: Alert rules, incident rules, and notification rules are CEL expressions

Status: accepted, 2026-12-14. Settles decisions 1, 2, and 5 of the
[rename plan, issue #23](https://github.com/fubfrug/ops-desk/issues/23), which
[ADR 0024](./0024-events-alerts-and-incidents-replace-cases.md#settled-in-the-rename-plan) left
open.

## Context

[ADR 0024](./0024-events-alerts-and-incidents-replace-cases.md) stores every event, and says that
an alert is an event that needs attention. It did not say who decides that. An event can be as
harmless as a person logging in to a host. If every event raised an alert, the agent would
triage every login, and people would learn to ignore alerts. That is alert fatigue.

An organization decides what matters at three points:

| Point | Question | Rule list |
|---|---|---|
| Event to alert | Does this event need attention? | Alert rules |
| Alert to incident | Is this alert an incident, without waiting for the agent? | Incident rules |
| Any change to a record | Who is told about it, and does a phone ring? | Notification rules |

Each point needs rules that can test any field an event arrives with, such as its message or
host, with regexes and with "and", "or", and "not". The core evaluates alert rules on every
event, and again over hours of stored events when a rule changes, so a rule must not be able to
stall intake.

## Decision

### One language for every rule: CEL

Every rule is an expression in the [Common Expression Language](https://github.com/cel-expr)
(CEL), the language that Kubernetes admission policies use. CEL always finishes, has no side
effects, and was built to evaluate expressions that users write.

- **Library:** Google's `cel-expr-python`, a wrapper over the CEL C++ implementation. The slice
  that adds the engine first checks that it ships wheels for our Python version and platforms.
  If it does not, the core uses the pure-Python `cel-python`, with the same rule syntax.
- **Operators:** `==`, `!=`, `<`, `>`, `&&`, `||`, `!`, parentheses, and `in`.
- **Regexes:** `matches()` uses RE2, which runs in linear time, so a badly written pattern
  cannot stall intake. RE2 has no backreferences and no lookaround. `matches()` finds the
  pattern anywhere in the value, so write `^` and `$` to match the whole value.
- **Errors:** an evaluation error, such as reading a label the event does not have, counts as
  no match. The core logs it, and the rule preview shows it. Write `has(event.labels.team)`
  where a field may be missing.
- **Saving:** the core refuses a rule that does not parse or check, and names the position of
  the mistake.
- **Preview:** the rule editor shows how many stored records from the last 24 hours the rule
  would have matched, with examples. For a notification rule it also shows the message volume
  that the rule would send.
- **Where rules live:** each environment has one list of each kind. Each rule has a name. A
  record shows the name of the rule that acted on it, so people can see why it was raised,
  declared, or posted.

### Alert rules

An event raises an alert only when one of its environment's alert rules matches it. Every other
event is stored and goes no further.

- A rule is not tied to an alert source. The source is a field like any other.
- A rule reads every field the event arrived with, so each event stores them all:

  | Field | Holds |
  |---|---|
  | `event.message` | The event's text |
  | `event.host` | The host it is about |
  | `event.source` | The alert source that sent it |
  | `event.severity` | Its severity |
  | `event.labels.<name>` | One of its labels |
  | `event.annotations.<name>` | One of its annotations |

  ```cel
  event.severity == "critical"
    || (event.host.matches("^db-") && event.message.matches("(?i)out of memory"))
    || (event.source == "auth-log" && event.labels.outcome == "failure"
        && !event.labels.user.matches("^svc-"))
  ```

- Alert rules decide only whether a new alert is raised. An event with the fingerprint of an
  alert that is not closed belongs to that alert, as dedup does today.
- **Rule changes** apply to new events. Saving a change can also apply it to the last N hours of
  stored events:
  - It raises one alert per fingerprint that now matches, not one per event.
  - It never withdraws an alert already raised, because someone may be working it.
  - N cannot reach past `event_retention_days`.
  - The storm threshold applies, so a wide change does not start one triage per alert.
  - The change and its window write one audit entry.
- **Upgrade:** an upgraded environment starts with no alert rules, so it raises no alerts
  until someone writes them. The upgrade guide says to write rules first, in the pin file if
  needed. Until an environment has a rule, the core logs a warning at startup and shows it on
  the desk. Retroactive apply then raises alerts for the events that arrived in between.

### Incident rules

An incident rule declares an incident without waiting for the triage agent. For alerts that
match no rule, the triage agent has the authority to declare an incident.

- A rule reads the alert:

  | Field | Holds |
  |---|---|
  | `alert.severity`, `alert.title`, `alert.host`, `alert.service`, `alert.source` | The alert's own fields |
  | `alert.labels.<name>` | A label of its first event |
  | `alert.rule` | The name of the alert rule that raised it |
  | `alert.firing_count` | How many times it has fired |

  ```cel
  alert.labels.alertname == "PostgresDown"
    || (alert.severity == "critical" && alert.firing_count >= 5)
  ```

- **When rules run:** when an alert is raised, when it fires again, and when its state changes.
- **On a match:** the core declares an incident at once. The rule is the actor in the audit
  log, as `rule:<rule name>`. Triage still runs on the alert. The agent cannot undo a rule's
  incident, but a person can resolve it.
- **Grouping:** by default, alerts that match the same rule and share a fingerprint join that
  rule's incident. A different fingerprint gets its own incident, so two unrelated database
  failures in two regions stay apart. A rule can set a wider **group key**, a CEL expression
  such as `alert.labels.cluster`.
- A match joins the rule's `open` or `resolved` incident for that key. A `resolved` one reopens.
  With neither, the match declares a new incident.
- An alert links to at most one incident that is not closed, as
  [ADR 0024](./0024-events-alerts-and-incidents-replace-cases.md#one-incident-links-any-number-of-alerts)
  says.
- Conditions on elapsed time alone, such as "open for 30 minutes", wait until someone asks for
  them, because they need a timer that re-checks open alerts. Counts such as
  `alert.firing_count` work now.
- Saving a rule can apply it to alerts that are open now, never to past alerts.

### Notification rules

Notification rules decide what the core posts through the
[messaging seam](./0024-events-alerts-and-incidents-replace-cases.md#messaging-and-the-ticket-store),
and which posts ring a phone. Each environment has an ordered list.

- A rule reads `kind` (`event`, `alert`, or `incident`), `change` (what just happened), and the
  record's fields under `event`, `alert`, or `incident`.

  | `change` | Means |
  |---|---|
  | `raised` | An event arrived, or an alert was raised |
  | `declared` | An incident was declared |
  | `fired` | An alert's event fired again |
  | `state` | The record moved to another state |
  | `reopened` | The record moved back to `open` |
  | `triage` | A triage result was recorded |
  | `comment` | Someone commented |

- Each rule has one action:

  | Action | Effect |
  |---|---|
  | `notify` | Post, and ring the phone |
  | `post` | Post silently |
  | `skip` | Do not post |

- The first rule that matches wins, from the top, as in a firewall. An exception sits above
  the general rule it limits.
- With no match, changes to alerts and incidents post silently, and events are not posted.
- A posted event goes to its environment's alerts conversation.
- New environments start with two rules, and upgraded environments get the same two, which keep
  today's behavior. Both can be edited or deleted:

  ```cel
  // notify-incidents
  kind == "incident" && change in ["declared", "reopened"]

  // notify-pages
  kind == "alert" && change in ["raised", "reopened"]
    && alert.severity == "page" && !alert.in_incident
  ```

- An organization that wants every event to ring its on-call person writes `kind == "event"`
  with `notify`. That is its call.

## Consequences

- The core gains a dependency with native code, `cel-expr-python`. The pure-Python fallback
  keeps the rule syntax if the wheels are missing.
- After the slice that adds alert rules, an install raises alerts only when a rule matches.
  That upgrade is a one-way change in behavior, and the upgrade guide must lead with it.
- Each event now stores every field it arrives with. `event_retention_days` bounds the space.
- The audit log gains a `rule` actor type. The check constraint on `actor_type` from
  [ADR 0008](./0008-scoping-layer-and-audit-log-shape.md) needs a migration.
- Hooks in the [spec](../spec.md#hooks) use the same `kind`, `change`, and CEL filters, so there
  is one rule language in the product.
- Messaging platforms throttle bots. Telegram allows about 20 messages a minute in one group.
  A notification rule that posts every event can exceed that, and its posts then arrive late.
  The preview shows the volume before the rule is saved.
- People who write rules need to know CEL. The settings page and the install guides carry
  examples.

## Alternatives considered

- **Every event raises an alert, and a list of matchers keeps some events quiet.** Rejected:
  the default produces alert fatigue. An event as harmless as a login would be triaged.
- **Alert rules belong to each alert source.** Rejected: a rule can match `event.source` like
  any other field, so one list per environment is simpler.
- **Exact `label=value` matchers that must all match.** Rejected: they cannot test the message
  or the host, and have no regex and no "or".
- **A grammar of our own,** with `and`, `or`, `not`, and four operators. Rejected: CEL is a
  maintained standard that many operators already meet in Kubernetes.
- **Rules built in a form, with no text.** Rejected: such rules are hard to review, compare,
  and put in the pin file.
- **Splunk's SPL.** Rejected: it is proprietary, has no open specification and no Python
  evaluator, and is a search pipeline rather than a yes-or-no test.
- **Python's `re` for regexes.** Rejected: one pattern with catastrophic backtracking can take
  minutes on a single message and stall intake.
