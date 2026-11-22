# ADR 0007: One repo, two top-level packages, runner in Python

> **Critical invariant:** the `runner` package never imports `ops_desk`, `django`, or
> `procrastinate`. import-linter fails the build if it does. See
> [ADR 0004](0004-runner-trust-model.md).

Status: accepted, 2026-11-22

## Context

The [slice 1 plan](../plan/slice-1.md#decisions-to-make-at-the-start) leaves two decisions to
the first PR that needs them: the repo layout (decision 4) and the runner language
(decision 3). The runner is a separate deployable that lives inside the operated environment.
A later split into its own repo, or an open-source release, must stay cheap. The core and the
runner must also share protocol models, so the two ends cannot drift.

## Decision

- **One repo, one `pyproject.toml`, one `uv.lock`.** The core and the runner share tooling:
  ruff, pytest, and import-linter.
- **Two top-level packages:**

  | Package | What it is | Image |
  |---|---|---|
  | `ops_desk` | The core: the Django project, the API, and every job in `ops_desk/jobs.py` | `docker/core.Dockerfile` |
  | `runner` | The runner, started with `python -m runner` | `docker/runner.Dockerfile` |

- **The runner is written in Python.** That lets the core and the runner import the same
  protocol models. When those models arrive, they go in a third top-level package that both
  may import and that imports neither.
- **import-linter enforces the boundary.** The contract in `pyproject.toml` forbids `runner`
  from importing `ops_desk`, `django`, or `procrastinate`. CI runs `lint-imports` on every push
  and pull request.
- **The runner image copies only the `runner` package.** Core code never ships in it.

## Consequences

- Splitting the runner into its own repo later means moving one directory and its Dockerfile.
- The runner cannot reuse Django helpers. Shared code must live in the protocol package.
- The runner image installs no third-party dependencies yet. When the runner needs some, give
  it its own dependency list rather than the core's whole lock file.

## Alternatives considered

- **Two repos from the start.** Rejected: the protocol models would need a published package
  before there is a second consumer.
- **A runner in Go.** Rejected for now: the protocol models would need a second
  implementation in another language, and nothing yet needs Go's single static binary.
