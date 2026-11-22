# ops-desk

`ops-desk` is an operations ticketing service built for agents first and people second.
Monitoring opens a case, an agent triages it with read-only tools, and a person approves
changes or takes over from a phone over Telegram. A runner inside the operated environment
holds every credential, so the service itself never does.

Status: slice 1 in progress. The project skeleton runs: the core answers a health request,
and the runner container starts idle.

## Run it locally

You need Docker and [uv](https://docs.astral.sh/uv/).

1. Start the stack: `docker compose up --build`.
2. Check the core: `curl http://127.0.0.1:8080/health/`. The output is
   `{"status": "ok", "version": "dev"}`. A release image reports its version instead of `dev`.

The core listens on port 8080 and Postgres on port 5433, both on `127.0.0.1`. Set
`OPS_DESK_HTTP_PORT` or `OPS_DESK_DB_PORT` to change them.

### Enroll the local runner

The runner container restarts until it is enrolled.

1. Open `http://127.0.0.1:8080/runners/` and log in.
2. Select the environment and click **Create enrollment token**. The token works once and
   expires after one hour.
3. Run the enroll command with that token:

```bash
docker compose run --rm runner python -m runner enroll \
    --core-url http://core:8000 --token <token> --name local
```

4. Refresh the runner page. The runner shows `online` with its protocol and runner versions.

### Give the runner a policy and credentials

The runner refuses every tool call until it has a policy file. See
[ADR 0014](docs/adr/0014-evidence-tool-calls-and-the-runner-policy-file.md) for the format and
[ADR 0018](docs/adr/0018-read-only-ssh-and-forgejo-tools.md) for the SSH and Forgejo entries,
and [ADR 0020](docs/adr/0020-draft-runbook-prs-and-merge-polling.md) for the runbook PR entries.

1. Write `policy.toml` in the runner home (`/var/lib/ops-desk-runner`):

```toml
allowed_tools = ["promql", "ssh", "forgejo_read", "forgejo_pr_state", "open_runbook_pr"]

[credentials.prometheus]
endpoints = ["http://prometheus:9090"]

# SSH is limited by host name, not endpoint.
[credentials.ssh]
hosts = ["web-1.example.internal"]

[credentials.forgejo]
endpoints = ["https://git.example.internal"]

# The draft runbook PR tool may write only to the repositories listed here.
[credentials.forgejo_pr]
endpoints = ["https://git.example.internal"]
repositories = ["example-org/infra"]
```

2. Write `held_credentials.toml` in the runner home, readable only by the runner:

```toml
[prometheus]
endpoint = "http://prometheus:9090"
bearer_token = "<token>"

# For SSH, `endpoint` is the login user. The key's public half sits behind a ForceCommand.
[ssh]
endpoint = "ops-desk-ro"
private_key = """<OpenSSH private key>"""
known_hosts = """<known_hosts lines for each allowed host>"""

# A Forgejo token with only the read:repository scope.
[forgejo]
endpoint = "https://git.example.internal"
token = "<token>"

# Only for draft runbook PRs: a token that may push branches and open pull requests, and the
# deployment's agent signing key (an OpenSSH key) that signs each commit.
[forgejo_pr]
endpoint = "https://git.example.internal"
token = "<token>"
signing_key = """<OpenSSH private key>"""
author_email = "<the signing key's commit email>"
```

3. Restart the runner: `docker compose restart runner`.

### Give each environment its Anthropic API key

Triage runs headless Claude Code with the case's environment's own API key. See
[ADR 0022](docs/adr/0022-per-environment-anthropic-api-keys.md).

> **Critical invariant:** never store an API key in the database, a tracked file, or a log.

1. Create the file `agent-keys.env` in the repository root. Git ignores this file.
2. Add one line for each environment: `ANTHROPIC_API_KEY_<ORGANIZATION>__<ENVIRONMENT>=<key>`.
   Write the organization slug and the environment slug in upper case. Change each character
   that is not a letter or a digit to `_`. Join the two with `__`. For the `staging`
   environment in the `example-org` organization, the name is
   `ANTHROPIC_API_KEY_EXAMPLE_ORG__STAGING`.
3. Restart the worker: `docker compose up -d worker`.

If an environment has no key, its triage records a failed session and moves the case to
`awaiting-human`. If two environments map to the same name, such as `example-org` and
`example_org`, neither gets a key: each triage fails and names the clash. Rename one slug.

### Change the agent session limit

At most 2 agent sessions run at once in the whole deployment. A triage that finds every slot
taken waits for one to free. See [ADR 0021](docs/adr/0021-triage-guards-and-housekeeping.md).

1. Export `OPS_DESK_MAX_CONCURRENT_AGENT_SESSIONS` with the new limit, such as `3`. The limit
   must be at least 1.
2. Restart the worker: `docker compose up -d worker`.

### Turn on Telegram topics

Messaging stays off until you set a bot token. Each environment posts to its own supergroup.
See [ADR 0015](docs/adr/0015-messaging-seam-and-telegram-topics.md).

1. Create a bot with BotFather and copy its token.
2. For each environment, create a private supergroup and turn on topics.
3. Add the bot to each supergroup as an admin with the "manage topics" right.
4. Export `TELEGRAM_BOT_TOKEN` in your shell. Do not write the token in a file that git
   tracks.
5. Start the stack with the bot: `docker compose --profile telegram up --build`.
6. Open `http://127.0.0.1:8080/settings/`. For each environment, set `telegram_chat_id` to the
   chat ID of its supergroup, such as `-1001234567890`. An environment with no chat ID posts
   nothing.
7. Open `http://127.0.0.1:8080/chat-links/` and click **Get a link code**.
8. Send `/link <code>` to the bot. The bot replies "Linked."

### Turn on the email fallback and metrics

If Telegram cannot be reached, a `page` case opening goes to email instead. `/metrics/`
exports health for Prometheus. Both stay off until you set them. See
[ADR 0016](docs/adr/0016-email-fallback-and-health-metrics.md).

1. Export `FALLBACK_EMAIL_TO` with one or more addresses, separated by commas.
2. Export `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, and
   `DEFAULT_FROM_EMAIL` for your SMTP provider. Do not write the password in a tracked file.
3. Export `METRICS_TOKEN`. Prometheus sends this token as a bearer token.
4. Restart the stack: `docker compose up -d --build`.
5. Check the endpoint: `curl -H "Authorization: Bearer $METRICS_TOKEN" http://127.0.0.1:8080/metrics/`.
   The output contains `ops_desk_up 1`.

## Run the checks

1. Start Postgres: `docker compose up -d --wait db`.
2. Install the dependencies: `uv sync`.
3. Run the checks:

```bash
uv run ruff format --check .
uv run ruff check .
uv run lint-imports
uv run pytest
```

CI runs the same four checks on every push and pull request.

## Documents

| Document | What it holds |
|---|---|
| [`docs/spec.md`](docs/spec.md) | The agreed design |
| [`docs/plan/slice-1.md`](docs/plan/slice-1.md) | The first build slice |
| [`docs/adr/`](docs/adr/) | Decisions with real risk, one file each |

## Decisions

| ADR | Decision |
|---|---|
| [0001](docs/adr/0001-auto-run-allowlisted-actions-on-timeout.md) | Auto-run allowlisted actions when an approval times out |
| [0002](docs/adr/0002-break-glass-from-telegram.md) | Break-glass from Telegram with plans and goals |
| [0003](docs/adr/0003-adapter-seams.md) | Six adapter seams, one adapter each |
| [0004](docs/adr/0004-runner-trust-model.md) | The runner holds every credential and has the final say |
| [0005](docs/adr/0005-organization-and-environment-scoping.md) | Scope records by organization and environment from the start |
| [0006](docs/adr/0006-procrastinate-job-queue.md) | Use Procrastinate as the job queue |
| [0007](docs/adr/0007-repo-layout-and-runner-language.md) | One repo, two top-level packages, runner in Python |
| [0011](docs/adr/0011-runner-websocket-in-the-core-asgi-app.md) | The runner WebSocket lives in the core's ASGI app, without Django Channels |
| [0014](docs/adr/0014-evidence-tool-calls-and-the-runner-policy-file.md) | Evidence tool calls go through a case-scoped MCP endpoint to the runner's policy file |
| [0015](docs/adr/0015-messaging-seam-and-telegram-topics.md) | Telegram topics fed from the audit log, a long-poll bot, and chat account links |
| [0016](docs/adr/0016-email-fallback-and-health-metrics.md) | Email fallback as its own job, and health metrics read from the database |
| [0017](docs/adr/0017-pause-on-disconnect-and-late-tool-replies.md) | The runner holds replies across a dropped link, and late replies land on their record |
| [0022](docs/adr/0022-per-environment-anthropic-api-keys.md) | Each environment's Anthropic API key comes from its own environment variable |
| [0018](docs/adr/0018-read-only-ssh-and-forgejo-tools.md) | Read-only SSH through a ForceCommand key, and Forgejo read through the contents API |
| [0019](docs/adr/0019-agent-sessions-and-triage.md) | Agent sessions, session tokens, and the triage job |
| [0020](docs/adr/0020-draft-runbook-prs-and-merge-polling.md) | Draft runbook PRs through a runner tool, and merge detection by polling |
