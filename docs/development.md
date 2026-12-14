# Developing ops-desk

This guide is for people who change `ops-desk` itself. To install a release, use the
[install guides](install/README.md) instead.

## Run the stack from source

The root [`compose.yaml`](../compose.yaml) builds the images from this source tree and has
default secrets. Use it for development only. You need Docker and
[uv](https://docs.astral.sh/uv/).

1. Start the stack: `docker compose up --build`.
2. Check the core: `curl http://127.0.0.1:8080/health/`. The output is
   `{"status": "ok", "version": "dev"}`.

The core listens on port 8080 and Postgres on port 5433, both on `127.0.0.1`. Set
`OPS_DESK_HTTP_PORT` or `OPS_DESK_DB_PORT` to change them.

### Set up the local stack

The local runner container restarts until it is enrolled.

1. Run first-run setup in the core container:

   ```bash
   printf '%s\n' 'a-long-local-password' | docker compose exec -T core python manage.py setup \
       --organization acme --organization-name Acme \
       --environment staging --environment-name Staging \
       --username dev --role approver --password-stdin
   ```

   The output ends with an enrollment token and a `Next:` line.

2. Enroll the local runner with that token. Run this command, then paste the token at the
   silent prompt. `-e` with no value passes the variable from your shell, so the token stays
   out of your shell history and out of the process list:

   ```bash
   read -rs OPS_DESK_ENROLLMENT_TOKEN && export OPS_DESK_ENROLLMENT_TOKEN
   docker compose run --rm -e OPS_DESK_ENROLLMENT_TOKEN runner \
       python -m runner enroll --core-url http://core:8000 --name local
   unset OPS_DESK_ENROLLMENT_TOKEN
   ```

   The local stack has no `enroll` service, so ignore the `docker compose run --rm enroll`
   command in the `Next:` line.

3. Open `http://127.0.0.1:8080/runners/` and log in as `dev`. The runner shows `online`.

The [install guides](install/README.md) describe the policy file, the held credentials,
Telegram, email, metrics, and API keys. The local stack reads the same settings from your
shell, and the worker reads `agent-keys.env` from the repository root. Git ignores that file.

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

## Publish a release

The first release is `v0.1.0`. Push a tag of the form `vMAJOR.MINOR.PATCH`, such as `v0.1.0`.
The [release workflow](../.github/workflows/release.yml) builds the core and runner images
for `linux/amd64` and `linux/arm64` and pushes them to `ghcr.io/fubfrug/`. A tag without a
`-` also moves `latest`. The workflow refuses any other tag.

## Build images locally as a release

Build the images under the names a release publishes when you test the install guides
without a published release. The guides' compose files then find them on this machine.

1. Build both images with the version baked in:

   ```bash
   docker build --file docker/core.Dockerfile --build-arg OPS_DESK_VERSION=0.1.0 \
       --tag ghcr.io/fubfrug/ops-desk-core:0.1.0 .
   docker build --file docker/runner.Dockerfile --build-arg OPS_DESK_VERSION=0.1.0 \
       --tag ghcr.io/fubfrug/ops-desk-runner:0.1.0 .
   ```

2. Set `OPS_DESK_VERSION=0.1.0` in the core's and the runner's `.env`.
3. Follow [Install the core](install/core.md) and the guides after it. Where a guide clones
   the release tag, copy `deploy/core/` or `deploy/runner/` from your checkout instead,
   because the tag does not exist yet. `docker compose up` finds the local images and pulls
   nothing.

The core's `/health/` reports `"version": "0.1.0"`.

## Edit the install guides

The guides live in [`install/`](install/), and GitHub renders them on the repository page.
Link to another guide by its file name, such as `[runner](runner.md)`. Link to any other file
in the repository by its relative path.

## Documents

| Document | What it holds |
|---|---|
| [`spec.md`](spec.md) | The agreed design |
| [`plan/slice-1.md`](plan/slice-1.md) | The first build slice |
| [`adr/`](adr/) | Decisions with real risk, one file each |

## Decisions

| ADR | Decision |
|---|---|
| [0001](adr/0001-auto-run-allowlisted-actions-on-timeout.md) | Auto-run allowlisted actions when an approval times out |
| [0002](adr/0002-break-glass-from-telegram.md) | Break-glass from Telegram with plans and goals |
| [0003](adr/0003-adapter-seams.md) | Six adapter seams, one adapter each |
| [0004](adr/0004-runner-trust-model.md) | The runner holds every credential and has the final say |
| [0005](adr/0005-organization-and-environment-scoping.md) | Scope records by organization and environment from the start |
| [0006](adr/0006-procrastinate-job-queue.md) | Use Procrastinate as the job queue |
| [0007](adr/0007-repo-layout-and-runner-language.md) | One repo, two top-level packages, runner in Python |
| [0008](adr/0008-scoping-layer-and-audit-log-shape.md) | The shape of the scoping layer and the audit log |
| [0009](adr/0009-settings-registry-and-pin-file.md) | The settings registry, the pin file format, and who may change settings |
| [0010](adr/0010-auditing-refused-unauthenticated-requests.md) | Audit refused requests that prove no identity |
| [0011](adr/0011-runner-websocket-in-the-core-asgi-app.md) | The runner WebSocket lives in the core's ASGI app, without Django Channels |
| [0012](adr/0012-case-lifecycle-dedup-and-ticket-store.md) | The case lifecycle table, dedup identity, and the ticket store shape |
| [0013](adr/0013-clock-reopen-and-autoclose.md) | An injectable clock, reopen, link after close, and autoclose |
| [0014](adr/0014-evidence-tool-calls-and-the-runner-policy-file.md) | Evidence tool calls go through a case-scoped MCP endpoint to the runner's policy file |
| [0015](adr/0015-messaging-seam-and-telegram-topics.md) | Telegram topics fed from the audit log, a long-poll bot, and chat account links |
| [0016](adr/0016-email-fallback-and-health-metrics.md) | Email fallback as its own job, and health metrics read from the database |
| [0017](adr/0017-pause-on-disconnect-and-late-tool-replies.md) | The runner holds replies across a dropped link, and late replies land on their record |
| [0018](adr/0018-read-only-ssh-and-forgejo-tools.md) | Read-only SSH through a ForceCommand key, and Forgejo read through the contents API |
| [0019](adr/0019-agent-sessions-and-triage.md) | Agent sessions, session tokens, and the triage job |
| [0020](adr/0020-draft-runbook-prs-and-merge-polling.md) | Draft runbook PRs through a runner tool, and merge detection by polling |
| [0021](adr/0021-triage-guards-and-housekeeping.md) | Triage guards and housekeeping jobs |
| [0022](adr/0022-per-environment-anthropic-api-keys.md) | Each environment's Anthropic API key comes from its own environment variable |
| [0023](adr/0023-first-run-setup-commands-and-the-command-line-actor.md) | First-run setup commands act as a `command_line` actor |
| [0024](adr/0024-events-alerts-and-incidents-replace-cases.md) | Events, alerts, and incidents replace cases |
| [0025](adr/0025-rules-in-cel.md) | Alert rules, incident rules, and notification rules are CEL expressions |
