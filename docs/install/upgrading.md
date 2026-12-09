# Upgrade

> **Critical invariant:** back up Postgres before every upgrade. The core runs database
> migrations when it starts, and an older release cannot read a migrated database. See
> [back up and restore](backup-and-restore.md).

An upgrade changes `OPS_DESK_VERSION` and starts the new images. The core migrates the
database each time it starts, and the worker and bot wait until the core is healthy.

Upgrade the core first, then each runner, so the core and its runners run the same release.

## Read the release notes

1. List the releases:

   ```bash
   git ls-remote --tags https://github.com/fubfrug/ops-desk.git 'v*'
   ```

2. Read the commits between your release and the new one, such as from `v0.1.0` to `v0.2.0`,
   on GitHub: `https://github.com/fubfrug/ops-desk/compare/v0.1.0...v0.2.0`.
3. Look for changes in `deploy/`. A new required setting needs a value in `.env` before you
   start the new release.

## Upgrade the core

1. Go to the core folder, such as `/opt/ops-desk-core`.
2. Back up the database as in [back up and restore](backup-and-restore.md#back-up-the-database).
3. Get the new release's deploy files:

   ```bash
   git clone --depth 1 --branch v0.2.0 https://github.com/fubfrug/ops-desk.git /tmp/ops-desk-v0.2.0
   ```

4. Compare the new `.env.example` with yours, and add any new required setting to `.env`:

   ```bash
   diff .env.example /tmp/ops-desk-v0.2.0/deploy/core/.env.example
   ```

5. Copy the new deploy files over the old ones. Your `.env`, `agent-keys.env`,
   `compose.override.yaml`, and `pins.toml` are not in the release, so they stay:

   ```bash
   cp /tmp/ops-desk-v0.2.0/deploy/core/{compose.yaml,.env.example,agent-keys.env.example} .
   ```

6. Set `OPS_DESK_VERSION=0.2.0` in `.env`.
7. Pull the new images:

   ```bash
   docker compose pull
   ```

8. Start the new release:

   ```bash
   docker compose up -d --wait
   ```

   The core runs the migrations, then starts. The output shows
   `Container ops-desk-core-1 Healthy`.

9. Check the version:

   ```bash
   curl http://127.0.0.1:8000/health/
   ```

   The output is `{"status": "ok", "version": "0.2.0"}`.

If you use Telegram without `COMPOSE_PROFILES=telegram` in `.env`, add `--profile telegram`
to steps 7 and 8.

## Upgrade a runner

1. Go to the runner folder, such as `/opt/ops-desk-runner`.
2. Copy the new `compose.yaml` and example files from the new release's `deploy/runner/`.
3. Compare the new `policy.example.toml` and `held_credentials.example.toml` with your files
   in `config/`. Add any new tool you want to use.
4. Set `OPS_DESK_VERSION=0.2.0` in `.env`.
5. Pull the new image, then start it:

   ```bash
   docker compose pull runner
   docker compose up -d runner
   ```

6. Check the runner page at `https://ops.example.com/runners/`. The runner shows `online`
   with the new runner version.

The runner keeps its identity in the `runner-home` volume, so it does not enroll again.

## Upgrade from 0.1.0: cases become alerts

Release `0.1.0` called its central record a **case**. Later releases call it an **alert**, and
call each Alertmanager alert that reaches the core an **event**
([ADR 0024](../adr/0024-events-alerts-and-incidents-replace-cases.md)). The upgrade renames
everything in place. Every case keeps its ID and its comments, tool calls, ticket, agent
sessions, and Telegram topic.

### Settings

The migrations move stored values to the new keys. Your pin file still works with the old
keys, and the core logs a warning that names each new key.

1. Rename each old key in `pins.toml` to its new key in the table below.
2. Restart the core. The log shows no warning about renamed keys.

Warning: if a pin file sets both the old and the new key, the core stops at startup. Remove
the old key.

| Old key | New key |
|---|---|
| `case_token_budget` | `alert_token_budget` |
| `case_time_budget_minutes` | `alert_time_budget_minutes` |
| `storm_case_threshold` | `storm_alert_threshold` |

### Paths

The old paths answer `308 Permanent Redirect` to the new ones until `1.0`. A `308` keeps the
method and the body, so a script that posts to an old path still works. Change your scripts
and bookmarks to the new paths.

| Old path | New path |
|---|---|
| `/cases/` | `/alerts/` |
| `/cases/<id>/` | `/alerts/<id>/` |
| `/api/cases/` | `/api/alerts/` |
| `/api/cases/<id>/` | `/api/alerts/<id>/` |
| `/api/cases/<id>/comments/` | `/api/alerts/<id>/comments/` |
| `/api/cases/<id>/resolve/` | `/api/alerts/<id>/resolve/` |
| `/mcp/cases/<id>/` | `/mcp/alerts/<id>/` |

### API fields

| Where | Old field | New field |
|---|---|---|
| `GET /api/alerts/` | `cases` | `alerts` |
| `GET /api/alerts/<id>/` | `earlier_case` | `earlier_alert` |
| `GET /api/alerts/<id>/` | `later_cases` | `later_alerts` |
| Agent session `scopes` | `case:read` | `alert:read` |

The `alert` field of an alert, which holds the Alertmanager alert name, host, and service, keeps
its name.

### Audit log and jobs

> **Critical invariant:** the upgrade never rewrites an audit entry. See
> [ADR 0024](../adr/0024-events-alerts-and-incidents-replace-cases.md).

Entries written before the upgrade keep target type `case` and actions such as
`case.transition`. New entries use target type `alert` and actions such as
`alert.transition`, and their payloads say `earlier_alert` and `covered_alerts`. The timeline,
the Telegram topics, and the audit page show both. The audit API returns each entry as it was
written. If a script filters the audit API by action, match both names, such as
`case.transition` and `alert.transition`.

The migrations rename jobs that are queued or running at the upgrade, so none is lost:
`triage_case` becomes `triage_alert`, `post_case_event` becomes `post_alert_event`, and
`autoclose_resolved_cases` becomes `autoclose_resolved_alerts`.

## Roll back

A migration cannot be undone by starting the old images. To go back to the old release:

1. Set `OPS_DESK_VERSION` back to the old release in `.env`.
2. Copy back the old release's `compose.yaml` and example files.
3. Restore the backup from before the upgrade, as in
   [back up and restore](backup-and-restore.md#restore-the-database). The last restore step
   starts the old release.

Alerts and audit entries written after the backup are lost.
