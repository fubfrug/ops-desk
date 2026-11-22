# ADR 0001: Auto-run allowlisted actions when an approval times out

Status: accepted, 2026-11-21

## Context

The first operator works alone, with no on-call rotation. Alerts fire while the operator
sleeps, drives, or is away from a phone. Without a way for the agent to act when nobody
answers, a known fix waits hours for a human tap.

Most published guidance on agent approval gates says to fail closed: if nobody answers, deny.
One write-up puts it this way: an approval gate that defaults to approve on timeout "isn't an
approval gate; it's a delay." This decision goes against that guidance on purpose.

## Decision

When the agent proposes an allowlisted action that a person has promoted to auto-run, and no
approver answers before the deadline, the action runs.

- Only actions on the allowlist can auto-run. Each one is an Ansible playbook with fixed
  parameters, kept in version control.
- A new action starts as approval-only. Its proposals wait for a person, like anything off the
  allowlist.
- After N approved runs that succeeded, the core asks an approver: "Allow `<action>` to auto-run
  on timeout?" The approver picks one of three answers:
  - **Allow:** the action is promoted to auto-run.
  - **Remind me later:** the core asks again after another N approved, successful runs.
  - **Don't ask again:** the action stays approval-only, and the core never asks again.
- Promotion is never automatic. N defaults to 5 and is a setting. Each answer is a settings
  change, so it goes to the audit log and a config pin can override it.
- Default deadlines are 15 minutes for `page` and 4 hours for `ticket`. Both are settings.
- Each action can be marked "never auto-run."
- The runner's local policy file must also allow the action. See
  [ADR 0004](0004-runner-trust-model.md).
- Anything off the allowlist waits for a person forever. Break-glass never runs on a timeout.

## Consequences

- Known, codified fixes happen while the operator is unavailable.
- New actions fail closed until they have a track record and a person promotes them. This
  brings the design closer to the common fail-closed advice.
- A bad playbook can run with nobody watching. The blast radius is limited to what the
  playbook's fixed parameters allow.
- Every auto-run is logged on the case and in the audit log as "approved by timeout."
- The retro hook reviews cases where an auto-run happened, if they match its filter.

## Alternatives considered

- **Fail closed (deny on timeout).** This is safer and matches common advice. It was rejected
  because a solo operator would lose the main benefit of the agent.
- **Auto-run anything the agent judges safe.** This was rejected. The agent's judgment is not a
  control.

- **Promote automatically after N successful runs.** Rejected: a track record is evidence, not
  consent. A person decides.

## Failure and undo rules

- A failed run resets the count toward the next prompt to zero.
- A failed auto-run does not demote the action. It stays promoted. The failure is posted to the
  case, and an approver can demote the action by hand.
- An approver can undo "Don't ask again" in the UI. The count then starts again from zero.
