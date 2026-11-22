# ops-desk

`ops-desk` is an operations ticketing service built for agents first and people second.
Monitoring opens a case, an agent triages it with read-only tools, and a person approves
changes or takes over from a phone over Telegram. A runner inside the operated environment
holds every credential, so the service itself never does.

Status: design agreed, nothing built yet.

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
| [0006](docs/adr/0006-procrastinate-job-queue.md) | Use Procrastinate as the job queue (proposed until its spike passes) |
