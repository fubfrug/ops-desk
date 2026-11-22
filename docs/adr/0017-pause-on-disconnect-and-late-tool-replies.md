# ADR 0017: The runner holds replies across a dropped link, and late replies land on their record

> **Critical invariant:** a dropped link never cancels a step half way, and a reply never
> leaves the runner unredacted. The runner redacts before it holds. See
> [ADR 0004](0004-runner-trust-model.md).

Status: accepted, 2026-11-22

## Context

[ADR 0004](0004-runner-trust-model.md) says that when the connection drops, the runner
finishes the current step, holds the results, and pauses until the connection returns. After
ticket #9, a drop cancelled the runner's tool calls in flight, and the core failed every
waiting call at once. A reply that arrived after a reconnect had a correlation ID that nobody
waited for, so the core refused it as "unexpected". Ticket #10 must decide where such late
replies go.

## Decision

### Runner: one outbox per process

- `runner.outbox.Outbox` lives as long as the runner process. `run_forever` passes the same
  outbox to every session.
- Tool calls run as tasks in the outbox, not in the session. A dropped link stops the
  heartbeats only. Each step runs to its end.
- A finished step hands its reply, already redacted, to the outbox. With a link up, the
  outbox sends it. Without one, the outbox holds it in memory.
- When a new session completes its handshake, the outbox sends every held reply, oldest
  first, before the session answers anything else.
- Pause needs no extra switch. A step only starts when the core sends a `ToolCall` over a
  link, so with no link no new step starts.

### Core: a call waits across the drop until its timeout

- Calls in flight belong to the runner, not to one connection. The connection registry keeps
  one pending map per runner ID, and every connection of that runner shares it.
- A drop no longer fails the waiting calls. A held reply that arrives on the next connection
  settles the original call, so the agent gets the real result.
- A call still has its timeout (`TOOL_CALL_TIMEOUT_SECONDS`, 60). When it runs out, the record
  becomes `timed_out` (a new `ToolCallStatus`), and the agent sees "The call timed out".
- A call that cannot be sent at all still fails at once as `failed`.

### Core: a late reply replaces the record it answers

- `ToolCallRecord` stores the call's `correlation_id`.
- When a reply arrives that no call waits for, the gateway looks for a record with that
  runner and correlation ID whose status is still `pending` or `timed_out`. If it finds one,
  it stores the reply's status and output on the record and writes a `case.tool_result`
  audit entry with `"late": true`. The runner is that entry's actor, because the runner
  delivered the reply. The record's own actor stays the user or agent who asked.
- A reply that matches no such record is refused as "unexpected", as before. A runner cannot
  overwrite a finished record or another runner's record.

### No protocol change

Held replies are ordinary `ToolResult`, `ToolError`, and `Refusal` messages with their
original correlation IDs. The protocol stays at version 2.

## Consequences

- The case log shows what each step really returned, even when the link dropped during it.
- The agent waits up to 60 seconds through a short drop instead of getting an error and
  possibly running the step again.
- A record left `pending` by a core restart also takes its late reply, since the database
  keeps the correlation ID.
- Held replies are in memory only. If the runner process stops while it holds replies, they
  are lost, and their records stay `pending` or `timed_out`.
- A reply sent into a link that is dead but not yet detected is lost, because the protocol
  has no delivery acknowledgement. The record then shows `timed_out`. Add an acknowledgement
  if this happens in practice.
- The `runners` app now imports `ops_desk.evidence.tool_runs` from the gateway, to record
  late replies. The two apps depend on each other at module level, without an import cycle.

## Alternatives considered

- **Fail on drop, then update the record when the reply arrives.** Rejected: the agent gets an
  error for a step that is about to succeed, and may repeat it.
- **Drop late replies.** Rejected: the step ran on a host, and the case log must show what it
  returned.
- **Persist held replies on the runner's disk.** Rejected for now: it adds a store to the
  runner for a rare case. Revisit if runner restarts during drops turn out to matter.
- **A new protocol message for held replies.** Rejected: the original reply already carries
  everything the core needs.

## Amendments

### 2026-11-22: finishing a tool call locks its record

The request's timeout and a late reply can finish the same call at once. Each finish now
locks the record with `SELECT ... FOR UPDATE` and reads it again. A record that already
holds a final outcome (`completed`, `refused`, or `failed`) takes no further write, so a
stale timeout can never replace a delivered reply. A late reply still replaces `timed_out`.
