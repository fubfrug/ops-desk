# ops-desk specification

`ops-desk` is an operations ticketing service built for agents first and people second.
Monitoring opens a ticket, an agent triages it, and a person approves or steps in from a
phone. This document is the agreed design. Write it for a developer who builds a slice and
needs to know what is settled.

Status: agreed on 2026-11-21. Nothing is built yet. Decisions with real risk have an ADR in
[`adr/`](adr/). The first build slice is planned in [`plan/slice-1.md`](plan/slice-1.md).

## Contents

- [Glossary](#glossary)
- [Scope](#scope)
- [Architecture](#architecture)
- [Alerts and tickets](#alerts-and-tickets)
- [Triage](#triage)
- [Actions and approval](#actions-and-approval)
- [Messaging](#messaging)
- [Hooks](#hooks)
- [Settings](#settings)
- [Identity and tenancy](#identity-and-tenancy)
- [Runner](#runner)
- [Reliability](#reliability)
- [Testing](#testing)
- [Build slices](#build-slices)
- [First deployment: Floor Watch](#first-deployment-floor-watch)

## Glossary

| Term | Meaning |
|---|---|
| Alert | An event that needs attention, and the internal record of it. It holds agent sessions, outcomes, approvals, and the audit trail. The core always owns it. |
| Ticket | The view of an alert that people see: title, status, severity, comments. A ticket store adapter keeps it. |
| Fingerprint | The key that groups repeat events: alert name, host, and service. An event with the fingerprint of an alert that is not closed belongs to that alert. |
| Rule | A CEL expression that an environment configures. Alert rules decide which events raise alerts, incident rules declare incidents, and notification rules decide what is posted. See [ADR 0025](adr/0025-rules-in-cel.md). |
| Trigger | The `kind` and `change` that start a hook, such as an alert that resolved. |
| Outcome | The result of triage, picked from a configured list. Each outcome maps to one handler. |
| Handler | Coded behavior that an outcome or hook triggers, such as `run_action` or `open_pr`. |
| Action | An allowlisted, parameterized change that the runner can execute, such as an Ansible playbook. |
| Runner | The process inside the operated environment. It holds every credential and runs every tool that touches that environment. |
| Core | The service that holds alerts, the agent's reasoning, approvals, messaging, and hooks. It never holds environment credentials. |
| Break-glass | A time-boxed session, opened by a person with TOTP, in which commands outside the allowlist can run. |
| Plan | In break-glass, a summary and numbered steps that a person approves once. |
| Goal | In break-glass, an objective with host and time bounds that the agent pursues without asking for each step. |
| Hard stop | A destructive operation that always pauses for approval, even inside a goal. |
| Pin | A setting fixed by a config file. The UI shows a pinned setting as read-only. |
| Organization | The top tenant: one company, one MSP, or one operator. |
| Environment | A unit of operated infrastructure inside an organization, such as `production` or one MSP client. |

## Scope

### In v1

- One organization in production use, but with organization and environment scoping in place.
- Alertmanager as the alert source, Telegram as the messaging channel, Ansible as the action
  runner, and headless Claude Code as the agent runtime.
- A built-in ticket store and an HTMX web UI.

### Not built until a decision says so

Signup, billing, PSA adapters (ConnectWise, HaloPSA, Autotask), Slack or Teams adapters, a
self-hosted installer for other operators, SOC 2 work, and organization-level settings
inheritance.

The design keeps a door open to a SaaS product for infrastructure operations teams and
managed-cloud MSPs. That path is under exploration, not committed. The rule is to build what
the first deployment needs, in a shape a SaaS version would not have to remove.

## Architecture

```mermaid
flowchart LR
    AM[Alertmanager] -->|webhook + bearer token| Core
    Human((Operator)) <-->|Telegram| Core
    Human <-->|web UI| Core
    Core <-->|MCP tools| Agent[Agent session]
    Runner -->|outbound WebSocket| Core
    Runner --> Hosts[(Hosts, databases, Ansible)]
    Core --> TS[Ticket store adapter]
```

- The core is a Django 6.1 project. It exposes a JSON HTTP API as the single source of truth,
  an MCP server over that API for agents, a CLI, and an HTMX web UI.
- The core uses its own Postgres database and Procrastinate, a Postgres-backed job queue and
  scheduler. It uses no Redis. See [ADR 0006](adr/0006-procrastinate-job-queue.md).
- Agent sessions run beside the core. They reach the environment only through MCP tools that
  the core forwards to the runner.
- The runner is a separate container. See [Runner](#runner).
- The product ships as a Docker image and a Compose file.

### Adapter seams

Each integration sits behind a small interface. Only the first adapter in each row is built.

| Seam | First adapter | Likely next |
|---|---|---|
| Alert source | Alertmanager webhook | Generic JSON webhook, Grafana, Uptime Kuma |
| Messaging | Telegram bot | Slack, Teams, email |
| Action runner | Ansible playbook | Shell command, HTTP call |
| Agent runtime | Headless Claude Code with an API key | Codex, others |
| Evidence tools | PromQL, read-only SSH, Forgejo read | Loki, cloud provider APIs |
| Ticket store | Built-in store | PSA systems |

See [ADR 0003](adr/0003-adapter-seams.md).

## Alerts and tickets

### Sources

- Every event is stored. An event raises an alert only when one of its environment's alert
  rules matches it, and an event with the fingerprint of an alert that is not closed joins
  that alert. See [ADR 0025](adr/0025-rules-in-cel.md#alert-rules).
- Notification rules decide which changes notify the operator. By default, a `page` alert and
  a declared incident notify at once.
- An operator can open an alert from the web UI, the CLI, or a Telegram message. A manual alert
  has no fingerprint, so dedup does not apply. It gets the same triage as an alert from monitoring.
- A plain Telegram message in the General topic creates an alert at once. The bot replies with a
  summary, a link, and an Undo button.

### Alert and ticket split

The core always owns the alert: agent sessions, outcomes, approvals, break-glass records, hook
runs, and the audit log. The ticket store adapter mirrors only title, status, severity, and
comments. A third-party ticket system can never hold or enforce approvals.

### Lifecycle

`open` → `triaging` → `awaiting-human` or `remediating` → `resolved` → `closed`

- A repeat event joins the alert and adds no comment. The alert shows its events grouped by
  fingerprint, with how many times it fired and when.
- A recovered event adds a "recovered" comment. Recovery never closes an alert, because a
  flapping alert is itself a finding.
- A resolved alert closes on its own after 7 days. The window is a setting.
- If the source fires again inside that window, the same alert reopens.
- If the source fires after the alert closes, a new alert opens, linked to the old one. The agent
  sees the earlier history.

### Incidents

- The triage agent, an incident rule, or a person declares an incident. An incident links any
  number of alerts, and an alert links to at most one incident that is not closed.
- An incident goes `open` → `resolved` → `closed`. Settings decide whether it resolves on its
  own when its alerts resolve, whether the agent may resolve it, and whether a person may close
  it before its window ends.
- See [ADR 0024](adr/0024-events-alerts-and-incidents-replace-cases.md#lifecycle-states) and
  [ADR 0025](adr/0025-rules-in-cel.md#incident-rules).

### Retention

Alerts, incidents, tickets, and the audit log are kept forever. Events are deleted after
`event_retention_days` (default 30), except events with a comment and events linked to an
alert, which are kept as long as the alert. Agent transcripts are kept for 1 year by default.

## Triage

1. The agent links the runbook for the alert. The alert rule's `runbook_url` annotation names
   it.
2. If no runbook exists, the agent drafts one, opens a PR, and links the draft on the PR branch
   at once, labeled "draft, unreviewed." The link moves to the main branch when the PR merges.
3. The agent gathers evidence with read-only tools. Every tool call is logged on the alert.
4. The agent picks exactly one outcome and records its evidence, its confidence, and the
   runbook it used.

### Outcomes

Outcomes are data. You add, rename, or retire them in the UI or pin them in config. Each has a
name, a description that goes into the agent's prompt, and one handler from a fixed set:
`resolve`, `run_action`, `open_pr`, `ask_human`, `hand_off`, `none`.

| Default outcome | Handler |
|---|---|
| Noise: resolve, and propose a PR to tune the alert rule | `resolve` |
| Auto-remediate with an allowlisted action | `run_action` |
| Propose a change as a PR | `open_pr` |
| Escalate with findings and a question | `ask_human` |
| Investigate deeper in a longer session | `hand_off` |

### Guards

- At most 2 agent sessions run at once.
- Each alert has a token and time budget. Going over it forces the Escalate outcome. The triage
  of a directly declared incident uses the same budget.
- When more than `storm_alert_threshold` alerts (default 5) are raised within
  `storm_window_seconds` (default 120), the core treats them as a storm. Alerts raised by any
  path count, and events do not. One triage covers the group, and it can declare one incident
  for it. Each environment sets its own threshold and window.
- Sonnet is the default model. Opus runs the Investigate deeper outcome and break-glass goals.
- A monthly spend cap stops new agent sessions. Alerts then wait for a person, and the
  operator gets a notification.

All guard values are settings.

## Actions and approval

Every change to the environment goes through one of these tiers. No agent token can approve
anything.

| Tier | Who starts it | Approval | Runs on timeout |
|---|---|---|---|
| Read-only evidence | Agent | None. Read-only credentials cannot change anything. | Not applicable |
| Allowlisted action | Agent | An approver taps Approve, or the timeout passes | Only after a person promotes the action |
| Infrastructure change | Agent | An approver merges the PR | Never |
| Break-glass plan | Operator, with TOTP | One approval for the whole plan | Never |
| Break-glass goal | Operator, with TOTP | One approval for the goal and its bounds | Never |
| Hard stop inside a goal | Agent | An approver taps Approve | Never |

### Allowlisted actions

- Each action is an Ansible playbook in the environment's infrastructure repo, with fixed
  parameters, such as one service from a fixed list on one host.
- The runner executes the playbook with `--limit`. The output goes on the alert.
- A new action is approval-only. After N approved runs that succeeded (default 5), the core
  asks an approver whether to allow auto-run on timeout. The answers are **Allow**, **Remind me
  later** (ask again after another N runs), and **Don't ask again**. Promotion is never
  automatic.
- Default timeouts for promoted actions are 15 minutes for `page` and 4 hours for `ticket`.

See [ADR 0001](adr/0001-auto-run-allowlisted-actions-on-timeout.md).

### Break-glass

1. The operator sends `/breakglass <alert>` as a reply to the alert's post, or in its
   incident's conversation, and enters a TOTP code.
2. The operator either approves a plan or grants a goal.
   - A plan shows a short summary and numbered steps, each tagged `read`, `change`, or
     `destructive`. A **View full plan** button opens every exact command on a phone-friendly
     page. Long SQL can be downloaded as a file.
   - A goal states an objective, the allowed hosts, and a time box of up to 4 hours by default.
3. The agent runs the work and posts a short status line after each step.
4. A step outside the approved scope pauses that branch and asks. In-scope work continues.
5. Read-only investigation runs without approval.
6. When the session closes, the core opens a follow-up alert to codify every change into
   Ansible. The agent drafts that change as a PR.

`/stop` halts a plan or goal at once and needs no TOTP. Voice notes work for instructions. An
approval always needs a button tap.

See [ADR 0002](adr/0002-break-glass-from-telegram.md).

## Messaging

- v1 supports Telegram only. The messaging seam must accept Slack, Teams, or another app
  later with no change to approvals, TOTP, or audit. The seam has three calls:
  `open_conversation`, `post` with an optional `reply_to`, and `receive`. See
  [ADR 0024](adr/0024-events-alerts-and-incidents-replace-cases.md#messaging-and-the-ticket-store).
- Each environment has one shared alerts conversation. An alert posts once when it is raised,
  and its later entries post as replies to that post. Each incident has its own conversation
  with its merged timeline.
- A reply to an alert's post is a comment on that alert. A message in an incident's
  conversation is a comment on that incident. The agent replies in the same place.
- The General topic takes new alerts and ad-hoc questions. A question that uses only
  read-only tools creates no alert. Any action creates an alert first.
- A pinned Digest topic gets a daily summary of what the agent handled alone.
- Notification rules decide what is posted and which posts ring a phone. See
  [ADR 0025](adr/0025-rules-in-cel.md#notification-rules).
- Email through the deployment's SMTP provider is the fallback when the bot cannot reach
  Telegram.

## Hooks

A hook is a trigger, an optional filter, and one action. "Event" here would clash with the
event record, so a hook has a **trigger**.

- **Triggers:** a `kind` and a `change`, as in
  [notification rules](adr/0025-rules-in-cel.md#notification-rules), such as `alert` with
  `raised`, `incident` with `declared`, or `alert` with `state`. Approvals and break-glass add
  their own kinds: `approval` with `timed_out`, and `breakglass` with `closed`.
- **Filters:** a CEL expression over the record, such as
  `alert.severity == "page" && alert.reopened`. See [ADR 0025](adr/0025-rules-in-cel.md).
- **Actions:** `agent_session` (a named skill and a prompt template) and `webhook`. Hooks never
  run playbooks, and never post or notify: notification rules do that.

Hooks run after the trigger, never block a transition, retry with backoff, and log failures on
the record. Work started by a hook carries a depth counter, and hooks do not fire past depth 1.
Hook sessions count toward the concurrency limit and the spend cap.

The shipped retro hook runs on resolved alerts that were a `page`, were reopened, used
break-glass, had their outcome overridden, or went over budget. A retro proposes changes as
PRs against the versioned agent-config directory: skills, outcome descriptions, prompts, and
runbooks. A retro never edits live behavior.

## Settings

- Every setting lives in the database and can be edited in the UI.
- A config file loaded at startup can pin any setting by key. A pinned setting is read-only in
  the UI and shows "managed by code" with the file path.
- The UI also offers short-lived overrides that expire on their own: mute a fingerprint, snooze
  for N hours, or "away: allow auto-run on timeout."
- Every settings change goes to the audit log with the actor and the time.
- All settings belong to an environment.

## Identity and tenancy

- Records are scoped by `Organization` → `Environment`. All queries go through one scoping
  layer, so no view or task can read across environments by accident.
- A user belongs to an organization and holds a role in each environment.
- Approval rights come from the user's role. A config pin can restrict who holds the approver
  role.
- A user links chat accounts with a one-time code. Each link is stored as a provider plus an
  external ID.
- TOTP enrollment belongs to the user.
- Each agent session gets its own token. The token expires when the session ends and has no
  approve scope.
- Every audit entry names a human user, an agent session, a runner, or the system timer.
- The web UI uses Django login. Network restriction is a deployment choice.
- Each alert source authenticates with its own bearer token.
- Each environment sets its own model provider and API key. Nothing depends on a host login.

See [ADR 0005](adr/0005-organization-and-environment-scoping.md).

## Runner

- The runner is a separate container that connects out to the core over a WebSocket on port
  443. The core never connects in. Tool calls and results flow both ways at once over that
  connection.
- The runner holds every credential for its environment: SSH keys, database roles, and the
  break-glass key.
- Every tool that touches the environment runs in the runner: evidence tools, actions, and
  break-glass commands.
- A runner belongs to exactly one environment.
- **Enrollment:** the operator runs one command with a one-time token from the UI. The runner
  generates its key pair locally. The private key never leaves the host. A runner can be
  revoked at once.
- **Local policy:** a policy file controlled by the environment owner is the final authority.
  It sets the allowlisted actions, the hard-stop patterns, the hosts each credential may
  reach, and whether break-glass is allowed. An approval from the core is necessary but not
  sufficient. Refusals are logged on both sides.
- **Redaction:** the runner scrubs secrets from output before it leaves. It uses known secret
  patterns plus the values of credentials it holds. Each redaction is marked in the output.
- **Disconnect:** if the connection drops during work, the runner finishes the current step,
  holds the results, and pauses until the connection returns. The core marks the runner
  offline.
- **Versions:** the protocol carries a version. The core supports the current version and the
  two before it, warns when a runner falls behind, and refuses older runners with a reason.

See [ADR 0004](adr/0004-runner-trust-model.md).

## Reliability

- The core's own health, including the Telegram connection, is exported as Prometheus
  metrics.
- `OpsDeskDown` and `RunnerDisconnected` alerts go to email directly, never through
  `ops-desk`.
- The core runs its own Postgres in its Compose stack. The deployment backs it up.

## Testing

Build these test-first, because a bug in them causes real harm:

- dedup, reopen, and autoclose;
- the alert and incident state machines;
- rule evaluation and retroactive apply;
- approval checks: exact-match plans, goal scope, timeout auto-run, and no approve scope on
  agent tokens;
- the hard-stop matcher;
- runner local policy enforcement;
- secret redaction;
- TOTP step-up;
- the settings pin and override rules;
- environment scoping;
- audit completeness: every action has an actor.

UI and adapter glue get ordinary coverage.

## Build slices

1. **Slice 1:** event ingestion, alerts with dedup and lifecycle, the ticket store seam, the
   organization and environment scoping, the runner with read-only evidence tools, a basic web
   UI, Telegram topics, and read-only triage that links or drafts runbooks. Slice 1 runs in
   production before slice 3 starts. See [`plan/slice-1.md`](plan/slice-1.md).
2. **Slice 2:** outcomes and handlers, PR proposals, manual and Telegram alerts, the hook engine,
   and the retro hook.
3. **Slice 3:** allowlisted actions with timeout auto-run.
4. **Slice 4:** break-glass: TOTP, plans, goals, hard stops, and voice.
5. **Slice 5:** the digest, settings polish, and the spend cap.

## First deployment: Floor Watch

Floor Watch is the first deployment. The rule for that environment is that every server change
goes through infrastructure as code, so the `ops-desk` deployment lives in the Floor Watch
infrastructure repo.

- The core and the runner run as separate containers on a private network.
- The deployment ships the Compose stack, the runner's local policy file, and the pinned
  settings. Secrets come from an encrypted secrets store, never from the repo.
- Alertmanager gets a webhook receiver for `ops-desk` with a bearer token. The existing email
  receiver stays for `page` alerts and for `OpsDeskDown`.
- Each alert rule gets a `runbook_url` annotation.
- The existing database backup job covers the `ops-desk` Postgres, with its own
  `DatabaseDumpMissing` check.
- Agent PRs to the infrastructure repo use a signing key for the agent. Only the operator
  merges them.
