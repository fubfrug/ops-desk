# ADR 0002: Break-glass from Telegram with plans and goals

Status: accepted, 2026-11-21

## Context

During an outage the operator may be away from a laptop, sometimes driving. The fix may need
commands that are not on the allowlist, including long SQL. Approving each command on a phone
is slow, unreadable for long commands, and unsafe while driving.

The deployment rule is that every server change goes through Ansible or OpenTofu. Hand fixes
are allowed only to stop an outage, and must be codified afterward.

## Decision

Break-glass is a time-boxed session that the operator opens with `/breakglass <case>` and a
TOTP code. Inside the session the operator approves intent and scope once, in one of two
forms:

- **Plan:** a short summary plus numbered steps, each tagged `read`, `change`, or
  `destructive`. Full commands are one tap away on a phone-friendly page. One approval covers
  the plan.
- **Goal:** an objective, the allowed hosts, and a time box of up to 4 hours by default. The
  agent investigates and acts without asking for each step, and reports each step afterward.

Guardrails:

- A pinned list of hard stops always pauses for approval, even inside a goal. Examples:
  `DROP`, `TRUNCATE`, `DELETE` or `UPDATE` without `WHERE`, Postgres promotion, `rm` under data
  paths, reboot of a database host, and anything that touches backups.
- Read-only investigation runs with read-only credentials and needs no approval.
- A step outside the approved scope pauses that branch and asks.
- `/stop` halts the work at once and needs no TOTP.
- Voice notes can give instructions. Approvals always need a button tap.
- Nothing in break-glass runs on a timeout.
- The privileged key lives only in the runner. The agent proposes, and the runner executes
  only with a matching approval and only within its local policy.
- Closing the session opens a follow-up case to codify every change into Ansible.

## Consequences

- The operator can direct a recovery from a phone, or hand it off while driving.
- In goal mode the agent runs commands nobody has read. The host bounds, the time box, the hard
  stops, and the runner's local policy limit the damage.
- The hard-stop matcher is pattern matching. It is a seatbelt, not a guarantee. A command
  written to dodge the patterns can get through.
- A taken-over Telegram account alone cannot open break-glass, because TOTP is required.

## Alternatives considered

- **Approve each command.** Rejected: too slow mid-outage and unsafe while driving.
- **No break-glass from a phone.** Rejected: the operator is often away from a laptop.
- **Approve in the web UI only.** Rejected for v1: more steps mid-outage. Telegram plus TOTP is
  the chosen balance.
