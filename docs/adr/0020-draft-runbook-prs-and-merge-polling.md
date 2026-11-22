# ADR 0020: Draft runbook PRs through a runner tool, and merge detection by polling

> **Critical invariant:** the core never holds environment credentials. The PR credential and
> the agent signing key live only in the runner, and the runner's local policy has the final
> say on whether the PR tool runs and which repositories it writes to. See
> [ADR 0004](0004-runner-trust-model.md).

Status: accepted, 2026-11-22

## Context

Ticket #13 builds runbook drafting. When an alert has no runbook, the agent drafts one, opens
a PR in the infrastructure repository, and the case links the draft on the PR branch, labeled
"draft, unreviewed." When the PR merges, the link moves to the main branch
([spec](../spec.md#triage)). The operator confirmed that the PR goes through a runner tool
that can only open PRs (issue #1). The spec left open how the core learns of the merge:
polling, or a Forgejo webhook through the runner.

## Decision

### The `open_runbook_pr` tool

- Arguments: `repository` (`owner/name`), `path`, `title`, and `content`, all required, and
  an optional `description` for the PR body.
- The tool only adds one new file. `path` must be a relative `.md` path with no `..`. The
  runner clones the default branch, refuses if the file already exists, commits it on a new
  branch named `ops-desk/runbook-<name>-<random>`, pushes that branch, and opens the PR
  through `POST /api/v1/repos/{owner}/{repo}/pulls`. It never pushes to an existing branch.
- It has its own held credential, `[forgejo_pr]`, separate from the read-only `[forgejo]`
  token, so an owner can allow reads without allowing PRs. `HttpForgejo` still sends only
  `GET`.
- The policy entry `[credentials.forgejo_pr]` lists `endpoints` and `repositories`. A
  repository not listed is refused. The tool must also be in `allowed_tools`.
- The commit is signed with the deployment's agent signing key, an OpenSSH private key held
  as `signing_key` in `[forgejo_pr]`. The runner uses `git` with `gpg.format=ssh`, which
  calls `ssh-keygen`. The runner image installs `git`. The token reaches `git` through
  `GIT_CONFIG_*` environment variables, never the command line.
- The tool answers with JSON: the PR number and URL, the branch, the base branch,
  `draft_url` (the runbook on the PR branch), and `main_url` (the runbook on the base
  branch).

### The core side

- `open_runbook_pr` is an MCP tool on the case endpoint. An agent session needs the new
  `runbook:open_pr` scope, which triage sessions hold. A logged-in user may not call it.
- If a draft for the case, or for the same alert name in the environment, is open or merged,
  the core answers the agent with that draft's link and does not forward the call. One alert
  gets one PR, not one per case.
- A completed call, on time or late, stores a `RunbookDraft` row and a
  `case.runbook_draft_opened` audit entry in the same transaction as the tool result.
- The case's runbook link is, in order: the alert's `runbook_url` annotation; else the newest
  draft for the alert, on the PR branch labeled "draft, unreviewed" while open, on the base
  branch once merged. The JSON API returns it as `runbook` (`url`, `label`,
  `pull_request_url`). The case page, the triage prompt, and the Telegram posts show it.

### Merge detection: the core polls through the runner

- While a runner is connected, its connection runs a watch task. Every 5 minutes it sends a
  `forgejo_pr_state` tool call for each open draft in the runner's environment.
- `forgejo_pr_state` is a read. It uses the read-only `[forgejo]` credential and
  `GET /api/v1/repos/{owner}/{repo}/pulls/{number}`, and answers `state` and `merged`. It is
  not offered to the agent over MCP.
- A merged PR settles the draft as `merged` and the link moves to `main_url`. A PR closed
  without a merge settles as `closed`, and a later case may draft again. The runner is the
  audit actor of both, as `case.runbook_draft_merged` or `case.runbook_draft_closed`.
- The polls are not logged on the case as tool calls. Only a change of state is audited.

## Consequences

- A merge shows on the case within 5 minutes while the runner is connected. A merge during a
  disconnect shows at the first poll after the runner returns.
- The runner needs no inbound port and no new protocol message. The core needs no webhook
  secret.
- The watch task lives on the runner connection, because connections live only in the core's
  web process ([ADR 0011](0011-runner-websocket-in-the-core-asgi-app.md)). A job worker could
  not reach the runner.
- To use the feature, an owner adds both tools to `allowed_tools`, a `[credentials.forgejo_pr]`
  entry, and a `[forgejo_pr]` held credential. Without them, the agent's PR call is refused
  and the case shows no draft.
- `signing_key` and `author_email` are held values, so the redactor scrubs them from output.
- Only SSH signing keys are supported. A GPG key would need `gnupg` and a keyring in the
  runner image.

## Alternatives considered

- **A Forgejo webhook through the runner.** Rejected: the runner would need an inbound HTTP
  port, a webhook secret, and a new protocol message. ADR 0004 keeps the runner outbound
  only.
- **A Forgejo webhook to the core.** Rejected: the core would need a public endpoint and a
  Forgejo credential to verify the PR, and Forgejo may not reach the core at all.
- **Poll from a Procrastinate job.** Rejected: the worker process holds no runner connection.
- **Commit through the Forgejo contents API.** Rejected: Forgejo signs such commits with its
  own key, not the deployment's agent signing key.
- **Read PR state with the `[forgejo_pr]` token.** Rejected: reads use the read token, so the
  write token is used for one thing only.

## Amendments

### 2026-11-22: a draft can replace a dead runbook link

Issue #13 covers a dead `runbook_url` link as well as a missing one. The triage prompt now
tells the agent to open a draft when it cannot read the annotated runbook. Opening the draft
is the agent's report that the link is dead: the agent opens a draft only when the runbook
is missing or dead, so no separate "dead link" tool exists.

- `RunbookDraft.replaces_url` stores the case's `runbook_url` when the draft opens, and the
  `case.runbook_draft_opened` audit entry carries it as `replaces_url`. (Replaced by
  `DeadRunbookLink` in the next amendment.)
- `runbook_link` shows the annotation unless an open or merged draft for the same alert
  replaced that exact URL. Then the draft shows, and its main branch link once it merges.
- A draft closed without merging stops replacing the annotation, so the dead link shows
  again and the next triage can draft again.
- A draft that replaced one URL does not hide a different, working annotation.

### 2026-11-22: a dead link behind an existing draft

A follow-up review found a gap in the amendment above. The MCP guard opens one PR per alert,
so when the alert already had an open or merged draft, the agent's `open_runbook_pr` call
returned that draft and recorded nothing. A later case with a different dead annotation kept
showing the dead link, even after the draft merged.

- A new model, `DeadRunbookLink`, records each dead annotation: its `url`, the `case` where
  the agent found it dead, and the `draft` that replaces it. It replaces
  `RunbookDraft.replaces_url`. Migration `runbooks/0003` copies each `replaces_url` into a
  row and drops the field.
- When the agent calls `open_runbook_pr` and the alert has an open or merged draft, the guard
  still opens no PR. If the case has a `runbook_url` that no live draft replaces yet, the
  guard records it as a dead link of the existing draft, audits `case.runbook_link_dead` on
  the case, and tells the agent the case now links that draft.
- `runbook_link` shows the annotation unless a dead link with that exact URL belongs to an
  open or merged draft of the same alert. A different, working annotation still wins.
- The triage prompt tells the agent that the tool links an existing draft instead of opening
  a second PR.
- A separate "report dead link" tool was the alternative. It was not taken: the agent already
  calls `open_runbook_pr` for a dead link, and a second tool adds a choice it can get wrong.
