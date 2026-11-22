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
2. Check the core: `curl http://127.0.0.1:8080/health/`. The output is `{"status": "ok"}`.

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
[ADR 0016](docs/adr/0016-read-only-ssh-and-forgejo-tools.md) for the SSH and Forgejo entries.

1. Write `policy.toml` in the runner home (`/var/lib/ops-desk-runner`):

```toml
allowed_tools = ["promql", "ssh", "forgejo_read"]

[credentials.prometheus]
endpoints = ["http://prometheus:9090"]

# SSH is limited by host name, not endpoint.
[credentials.ssh]
hosts = ["web-1.floorwatch.internal"]

[credentials.forgejo]
endpoints = ["https://git.floorwatch.internal"]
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
endpoint = "https://git.floorwatch.internal"
token = "<token>"
```

3. Restart the runner: `docker compose restart runner`.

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
| [0015](docs/adr/0015-pause-on-disconnect-and-late-tool-replies.md) | The runner holds replies across a dropped link, and late replies land on their record |
| [0016](docs/adr/0016-read-only-ssh-and-forgejo-tools.md) | Read-only SSH through a ForceCommand key, and Forgejo read through the contents API |
