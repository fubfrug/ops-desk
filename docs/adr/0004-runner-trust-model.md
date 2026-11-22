# ADR 0004: The runner holds every credential and has the final say

Status: accepted, 2026-11-21

## Context

The agent needs to read from and change the operated environment. If the core held SSH keys
and database credentials, a breach of the core, or of a future SaaS control plane, would expose
every environment it serves. A SaaS customer's first question would be: "What if you get
breached?"

## Decision

A runner is a separate deployable that lives inside the operated environment. That holds even
when it runs on the same host as the core, as it does for Floor Watch.

- **Connection:** the runner connects out to the core over a WebSocket on port 443. The core
  never connects in. Calls and results flow both ways over the open connection, so a tool call
  takes under a second plus the command's own run time.
- **Credentials:** the runner holds every credential for its environment, including the
  break-glass key. The core and agent sessions never see them.
- **Tools:** every tool that touches the environment runs in the runner. The agent reaches the
  environment only through MCP tools that the core forwards.
- **Local policy:** a policy file controlled by the environment owner sets the allowlisted
  actions, the hard-stop patterns, the hosts each credential may reach, and whether
  break-glass is allowed. The runner refuses anything outside the file, even with a valid
  approval from the core. Refusals are logged on both sides.
- **Redaction:** the runner scrubs secrets from output before it leaves, using known patterns
  plus the values of the credentials it holds. Each redaction is marked.
- **Identity:** each runner has its own key pair, generated locally at enrollment with a
  one-time token. It can be revoked at once. A runner belongs to one environment.
- **Disconnect:** the runner finishes the current step, holds the results, and pauses until the
  connection returns.
- **Versions:** the protocol is versioned. The core supports the current version and the two
  before it.

## Consequences

- A compromised core cannot exceed any runner's local policy.
- Secrets do not reach the model provider or the transcripts, as far as redaction catches them.
  Redaction is best-effort.
- If the network itself is down, the runner pauses rather than continuing an approved plan
  offline. Revisit this if a real outage shows the need.
- The runner is a second deployable to build, version, and upgrade from day one.

## Alternatives considered

- **Credentials in the core.** Rejected: one breach exposes every environment.
- **Runner polls on a timer.** Rejected: minutes between agent turns is too slow.
- **Core connects in to the runner.** Rejected: it needs an inbound port in every environment.
