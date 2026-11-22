# ADR 0014: Evidence tool calls go through a case-scoped MCP endpoint to the runner's policy file

> **Critical invariant:** the core never holds environment credentials. The runner reads them
> from its own held credentials file, checks every call against its local policy file, and
> redacts every reply before it leaves. See [ADR 0004](0004-runner-trust-model.md).

Status: accepted, 2026-11-22

## Context

Ticket #9 builds the first evidence tool, PromQL, end to end. The agent calls an MCP tool on
the core. The core checks scope, forwards the call to the environment's runner, and logs the
call and the result on the case. [ADR 0004](0004-runner-trust-model.md) makes the runner's
local policy the final authority and requires redaction on the runner. Several shapes were
left open: the MCP transport, how a call names its case, the policy file format, and how a
failed call differs from a refused one.

## Decision

- **One MCP endpoint per case: `POST /mcp/cases/<id>/`.** The case is in the URL, so every
  tool call is scoped to that case and its environment. A caller who may not read the case
  gets 404 before any method runs. Tools take no case argument.
- **A small JSON-RPC view, not an MCP SDK.** The endpoint speaks the stateless subset of
  MCP's Streamable HTTP transport: one JSON-RPC message per POST, one JSON answer, no SSE
  stream, no session ID. It answers `initialize`, `ping`, `tools/list`, and `tools/call`.
  The view is an async Django view, so under uvicorn it awaits the runner's reply on the
  same event loop as the runner WebSocket.
- **Identity is a logged-in user for now.** Ticket #11 adds agent session bearer tokens to
  the same endpoint.
- **The call is logged before it is forwarded.** A `ToolCallRecord` row and a
  `case.tool_call` audit entry are written first, so a call that never returns still shows
  as `pending`. When the reply arrives, the row is updated and a `case.tool_result` audit
  entry holds the status and the redacted output. The output goes into the append-only audit
  log because the row can change and the audit log cannot.
- **The policy file is TOML** at `<runner home>/policy.toml`, read with the standard
  library. It lists `allowed_tools` and, per held credential, the `endpoints` it may reach:

  ```toml
  allowed_tools = ["promql"]

  [credentials.prometheus]
  endpoints = ["http://prometheus:9090"]
  ```

  A missing policy file refuses every call. A malformed one stops the runner from starting.
- **Held credentials live in a separate TOML file** at
  `<runner home>/held_credentials.toml`. Each table has an `endpoint`, and every other value
  is a secret that the redactor scrubs. The policy and the secrets are separate files, so
  the policy can sit in git and the secrets can come from SOPS.
- **Redaction runs on every reply, including refusal and error reasons.** It removes the
  exact held secret values first, then known patterns. Each removal becomes
  `[REDACTED:<kind>]`. Output past 200,000 characters is cut after redaction.
- **Protocol version 2 adds `ToolError`.** A `Refusal` means the policy said no. A
  `ToolError` means the policy said yes and the tool failed. The case shows `refused` or
  `failed` to match. A version 1 runner refuses every tool call, so the core still serves it.

## Consequences

- The MCP endpoint needs no new dependency, but it supports only what tools need. Add
  resources, prompts, or streaming only when a real client needs them.
- An agent session for one case cannot reach another case's tools by mistake, because the
  MCP URL names the case.
- Every tool call costs two audit entries, and large query output is stored twice (row and
  audit entry). That is acceptable at slice 1 volumes.
- The endpoint keeps Django's CSRF check for session logins. Ticket #11 must exempt
  requests that authenticate with a bearer token.

## Alternatives considered

- **The official `mcp` Python SDK.** Rejected for now: it brings its own ASGI stack and
  session handling, and it fits awkwardly inside Django views that must use the scoping
  layer.
- **One MCP endpoint with a `case_id` argument on every tool.** Rejected: every tool would
  repeat the scope check, and an agent could name the wrong case.
- **Report tool failures as a `ToolResult` with error text.** Rejected: the case log would
  show a failed call as completed.
- **YAML for the policy file.** Rejected: it needs a third-party parser in the runner image.
  TOML parses with the standard library.

## Amendments

### 2026-11-22: HTTP tools follow no redirect

The policy checks only the endpoint a call starts at. Python's default redirect handler
follows a redirect to any host and copies the `Authorization` header, so a held credential
could reach a host the policy never listed, or drop from HTTPS to HTTP. The runner's HTTP
helper (`runner.evidence_backends.send`, used by PromQL, Forgejo reads, and runbook PRs)
now refuses every redirect and reports it as a tool error. Checking each hop against the
policy was rejected: the Prometheus and Forgejo APIs do not need redirects, and a refusal
has no hop logic to get wrong.

### 2026-11-22: a user needs a writing role to call an evidence tool

This ADR let any logged-in user call the evidence tools "for now", until agent session
tokens arrived. Story 54 gives the tools to the agent. An agent session still needs its
`call_evidence_tools` scope. A logged-in user now also needs a writing role (operator or
approver) in the case's environment, so a viewer can read the case but cannot run a tool on
the runner. Refusing users outright was the stricter option. It was not taken because
operators keep a manual way to rerun a read-only check, and the review allowed a writing
role as the minimum.
