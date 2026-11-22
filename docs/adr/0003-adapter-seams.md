# ADR 0003: Six adapter seams, one adapter each

Status: accepted, 2026-11-21

## Context

`ops-desk` starts with one deployment, Floor Watch, but must work in other environments later,
possibly as a SaaS product for infrastructure operations teams and managed-cloud MSPs. MSPs
keep their tickets in a PSA such as ConnectWise or HaloPSA and will not move them. Teams use
Slack or Teams, not Telegram.

## Decision

The core knows nothing about any one environment. Each integration sits behind a small
interface:

| Seam | First adapter |
|---|---|
| Alert source | Alertmanager webhook |
| Messaging | Telegram bot |
| Action runner | Ansible playbook |
| Agent runtime | Headless Claude Code with an API key |
| Evidence tools | PromQL, read-only SSH, Forgejo read |
| Ticket store | Built-in store |

Only the first adapter in each row gets built. A second adapter gets built only when a real
environment needs it. Environment details such as host names, playbook names, and runbook
locations are configuration, not code.

The ticket store seam mirrors only fields people see: title, status, severity, and comments.
The core always owns the case, which holds approvals, outcomes, agent state, and the audit
log. A third-party ticket system never enforces approvals.

## Consequences

- Adding Slack, a PSA, or a new alert source means writing one adapter, not changing the core.
- Each seam costs an interface and a little indirection now.
- Interfaces designed from one adapter may need changes when the second one arrives. That is
  accepted. Do not design an interface for an adapter nobody has asked for.

## Alternatives considered

- **Hard-code Floor Watch integrations.** Rejected: it closes the door to other environments.
- **A general plugin system.** Rejected: too much abstraction for six seams with one adapter
  each.
