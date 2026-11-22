# ADR 0019: Agent sessions, session tokens, and the triage job

> **Critical invariant:** an agent session token never carries approve scope. The scope set
> has no approve member, `AgentSession.start` refuses it, and a database check constraint
> refuses it as well. See [Actions and approval](../spec.md#actions-and-approval).

Status: accepted, 2026-11-22

## Context

Ticket #11 builds read-only triage end to end. A case that opens or reopens gets a headless
Claude Code session. The session reaches the environment only through the case's MCP
endpoint ([ADR 0014](0014-evidence-tool-calls-and-the-runner-policy-file.md)), records a
structured result, and the case moves to `awaiting-human` (issue #1). The ticket leaves
open how the runtime seam looks, how a session authenticates, where the structured result
comes from, and what happens when a session cannot run.

## Decision

### The agent runtime seam

`ops_desk/agents/runtime.py` defines `AgentRuntime.start(SessionRequest) -> RunningSession`,
and `RunningSession.wait()` and `stop()`, which both return a `SessionOutcome` (result,
transcript, tokens used). The request carries the prompt, the MCP URL, the session token,
the model, and the token and time budgets. `configured.agent_runtime()` returns the one
adapter. Tests replace it with a scripted fake in every test (`tests/conftest.py`), so no
test can start Claude Code.

### The Claude Code adapter

`ops_desk/agents/claude_code.py` runs `claude --print --output-format stream-json` in a
subprocess, in an empty temporary directory that is also its `HOME`.

- The session token goes into an MCP config file with mode `0600`, never onto the command
  line. The API key goes into the child's environment only. Neither appears in a `repr`.
- `--strict-mcp-config` ignores every other MCP server. `--allowedTools mcp__ops-desk`
  allows the core's tools, and `--disallowedTools` refuses Claude Code's tools that could
  change files, run commands, or reach the web.
- The model is the `triage_model` setting, passed as is. Claude Code accepts its `sonnet`
  alias, which is the default.
- The structured result is the JSON object in the agent's final message. The prompt asks
  for exactly one object with `evidence`, `findings`, `confidence`, `runbook_used`, and
  `recommendation`. The core keeps only those fields and adds a `problem` when one is
  missing, so a bad answer still shows on the case instead of vanishing.
- Superseded by [ADR 0022](0022-per-environment-anthropic-api-keys.md): the API key is one
  per environment, from `ANTHROPIC_API_KEY_<ORGANIZATION>__<ENVIRONMENT>`. The first version read: the API key is
  one per deployment, from `ANTHROPIC_API_KEY`, with a key per environment to come later.

### Session tokens

- One `AgentSession` row per session, with a SHA-256 of a random token. The token
  authenticates only while the session is `running` and before `expires_at` (start plus the
  `case_time_budget_minutes` setting, as a backstop). Ending the session kills the token.
- The token reaches only its own case. A token used on another case's MCP URL gets 404,
  like any out-of-scope read. It is not a login for the JSON API or the web UI.
- The MCP view is CSRF-exempt, because a browser never sends a bearer token on its own. A
  logged-in user still gets Django's CSRF check, which the view runs by hand.
- `AgentSessionIdentity` is a scoping identity (its case's environment only) and the audit
  actor `agent_session:<id>` for the session start, both state changes, every tool call,
  and the result.

### The triage job

- `queue_triage(case)` in `ops_desk/jobs.py` defers `triage_case` with the lock
  `case-triage:<id>`, inside the transaction that opens or reopens the case.
- The job locks the case row and starts a session only if the case is still `open`. A
  duplicate or retried job therefore never starts a second session.
- A session that cannot start (no binary, no API key) ends as `failed`. The case still
  moves to `awaiting-human`, with the reason as the result's `problem`.
- The result is an append-only `case.triage_result` audit entry and the session's `result`
  field. The audit entry gives the timeline item and the Telegram post. The transcript is
  the session's `transcript` field, so the purge job can empty it after the retention
  period without touching the audit log.

### The prompt

It holds the alert, the case timeline, up to three linked earlier cases with their
timelines (which include earlier triage results), and the runbook link from the alert's
`runbook_url` annotation. The core does not fetch the runbook: reading the repository needs
credentials, and those live only in the runner ([ADR 0004](0004-runner-trust-model.md)).
The agent reads the runbook through the evidence tools.

## Consequences

- The worker image needs the `claude` binary on its `PATH` (or `CLAUDE_CODE_BINARY` set),
  and the worker needs `OPS_DESK_CORE_URL` and one
  `ANTHROPIC_API_KEY_<ORGANIZATION>__<ENVIRONMENT>` per environment (ADR 0022). Without the binary,
  every triage records a failed session.
- The job blocks a worker slot for the whole session. Ticket #12 adds the concurrency limit,
  the budget overrun that calls `stop()`, and storm grouping ([ADR 0021](0021-triage-guards-and-housekeeping.md)).
- A model that ignores the output format still produces a triage result, with a `problem`.

## Alternatives considered

- **A `record_triage_result` MCP tool for the structured result.** Rejected for now: the
  seam already returns a result, and a second path for the same data would need its own
  scope and state checks. Revisit if a runtime cannot produce a final message reliably.
- **Claude Code's `--json-schema` structured output.** Not used: the final-message JSON
  works with any Claude Code version and any later runtime.
- **The token in an environment variable expanded in the MCP config.** Rejected: expansion
  in `--mcp-config` files is not something to depend on, and a `0600` file in a private
  directory is no weaker.
