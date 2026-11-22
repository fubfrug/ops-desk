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
