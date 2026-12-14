# Configuration reference

> **Critical invariant:** secrets go only in `.env`, `agent-keys.env`, and
> `config/held_credentials.toml`, each readable only by its owner and never committed. Never
> put a secret in the database, in a tracked file, or on a command line.

`ops-desk` has three kinds of configuration:

| Kind | Where it lives | Who changes it | Takes effect |
|---|---|---|---|
| Core settings | `.env` and `agent-keys.env` in the core folder | The host's administrator | After `docker compose up -d` |
| Runner settings | `.env` and `config/` in the runner folder | The runner host's administrator | After `docker compose up -d runner` |
| Environment settings | The database, through `/settings/` | Operators and approvers in the web UI, or a pin file | At once |

## Core settings

These go in `.env` next to the core's `compose.yaml`. The file
[`deploy/core/.env.example`](../../deploy/core/.env.example) lists them all with comments.

| Setting | Required | Default | Meaning |
|---|---|---|---|
| `OPS_DESK_VERSION` | Yes | none | The release to run, without the `v`, such as `0.1.0`. `/health/` reports it |
| `DJANGO_SECRET_KEY` | Yes | none | Secret. Django's signing key for sessions and tokens. Changing it signs everyone out |
| `POSTGRES_PASSWORD` | Yes | none | Secret. The bundled Postgres password. Postgres keeps the value from the first start |
| `DJANGO_ALLOWED_HOSTS` | Yes | none | The core's public host names, separated by commas. Compose adds `localhost`, `127.0.0.1`, and `core` |
| `OPS_DESK_CORE_URL` | Yes | none | The core's public URL through the reverse proxy, such as `https://ops.example.com`. Printed links start with it, and sign-in trusts its origin. An `https` URL makes the sign-in cookies HTTPS-only |
| `OPS_DESK_TRUSTED_PROXIES` | No | `127.0.0.1` | Addresses or networks, separated by commas, that may send `X-Forwarded-Proto` and `X-Forwarded-For`. `*` trusts every client. See [trust the proxy's headers](core.md#let-the-core-trust-the-proxys-headers) |
| `OPS_DESK_BIND_ADDRESS` | No | `127.0.0.1` | The host address the core's HTTP port binds to |
| `OPS_DESK_HTTP_PORT` | No | `8000` | The host port of the core's plain HTTP |
| `OPS_DESK_MAX_CONCURRENT_AGENT_SESSIONS` | No | `2` | Agent sessions that may run at once in the whole deployment. At least 1 |
| `TELEGRAM_BOT_TOKEN` | No | empty | Secret. The bot token from BotFather. Empty turns messaging off |
| `FALLBACK_EMAIL_TO` | No | empty | Addresses, separated by commas, for `page` alerts when Telegram is down. Empty turns the email fallback off |
| `EMAIL_HOST` | No | `localhost` | The SMTP server host name |
| `EMAIL_PORT` | No | `587` | The SMTP server port |
| `EMAIL_HOST_USER` | No | empty | The SMTP login user. Empty means no login |
| `EMAIL_HOST_PASSWORD` | No | empty | Secret. The SMTP login password |
| `EMAIL_USE_TLS` | No | `true` | `true` uses STARTTLS to the SMTP server |
| `DEFAULT_FROM_EMAIL` | No | `ops-desk@localhost` | The sender address of fallback email |
| `METRICS_TOKEN` | No | empty | Secret. The bearer token for `/metrics/`. Empty turns `/metrics/` off (404) |
| `OPS_DESK_PIN_FILE` | No | empty | The pin file's path inside the containers. Empty means no pins |
| `DJANGO_LOG_LEVEL` | No | `INFO` | The log level of the core, worker, and bot: `DEBUG`, `INFO`, `WARNING`, or `ERROR`. Procrastinate's startup lines stay at `WARNING` or above, so setup command output stays readable |
| `COMPOSE_PROFILES` | No | empty | Set it to `telegram` to start the `bot` service with every `docker compose up` |

`agent-keys.env` holds one `ANTHROPIC_API_KEY_<ORGANIZATION>__<ENVIRONMENT>` line for each
environment that runs triage. Only the worker reads it. See [Anthropic API keys](api-keys.md).

Compose or the image sets these values. Do not set them in `.env`: `POSTGRES_HOST`,
`POSTGRES_PORT`, `POSTGRES_DB`, `POSTGRES_USER`, `OPS_DESK_INTERNAL_URL` (the worker's
`http://core:8000`), `FORWARDED_ALLOW_IPS` (from `OPS_DESK_TRUSTED_PROXIES`),
`CLAUDE_CODE_BINARY`, and `DJANGO_DEBUG` (always false).

## Runner settings

These go in `.env` next to the runner's `compose.yaml`. The file
[`deploy/runner/.env.example`](../../deploy/runner/.env.example) lists them with comments.

| Setting | Required | Meaning |
|---|---|---|
| `OPS_DESK_VERSION` | Yes | The release to run. Use the core's release |
| `OPS_DESK_CORE_URL` | To enroll | The core's URL as the runner reaches it, such as `https://ops.example.com`. The runner saves it at enrollment |
| `OPS_DESK_RUNNER_NAME` | To enroll | The runner's name on the runner page, such as `site-a` |
| `OPS_DESK_ENROLLMENT_TOKEN` | To enroll | The one-time token. Read it at a silent prompt for one command, as [Enroll the runner](runner.md#enroll-the-runner) shows. Never write it in `.env` |

The runner also reads two files from `config/`, mounted read-only at `/etc/ops-desk-runner/`:

| File | Holds | Owner and mode |
|---|---|---|
| `config/policy.toml` | The tools the core may call and what each credential may reach | Any, readable by uid 999 |
| `config/held_credentials.toml` | The secrets for each tool | uid 999, mode `600` |

See [install the runner](runner.md) for both formats.

## Settings in the web UI

Each environment has its own value for each of these settings. Change them at
`https://ops.example.com/settings/` as an operator or approver. Each change is written to the
audit log.

| Setting | Default | Meaning |
|---|---|---|
| `telegram_chat_id` | empty | The Telegram supergroup for this environment's alert topics. Empty posts nothing |
| `alert_host_label` | `instance` | The Alertmanager label that names the host in an alert fingerprint |
| `alert_service_label` | `service` | The Alertmanager label that names the service in an alert fingerprint |
| `triage_model` | `sonnet` | The model that runs triage |
| `alert_token_budget` | `200000` | Model tokens one alert may use before its session stops |
| `alert_time_budget_minutes` | `15` | Minutes one alert's agent session may run before it stops |
| `storm_alert_threshold` | `5` | More than this many new alerts inside the storm window counts as a storm |
| `storm_window_seconds` | `120` | The window, in seconds, for counting new alerts toward a storm |
| `autoclose_window_days` | `7` | Days a resolved alert stays resolved before it closes on its own |
| `transcript_retention_days` | `365` | Days to keep agent transcripts before the purge job empties them |
| `event_retention_days` | `30` | Coming with [slice 4](https://github.com/fubfrug/ops-desk/issues/29). Days to keep an event that has no comment and is linked to no alert |
| `incident_autoclose_window_days` | `7` | Coming with [slice 3](https://github.com/fubfrug/ops-desk/issues/28). Days a resolved incident stays resolved before it closes on its own. Never shorter than `autoclose_window_days`: the core refuses a change to either setting that would make it shorter |
| `incident_auto_resolve` | on | Coming with slice 3. On: the core resolves an incident when every linked alert has resolved, and the timeline says why. Off: the desk marks the incident "all alerts resolved" and waits for a person, or for the agent if `agent_can_resolve_incidents` is on. The core never resolves an incident with no alerts |
| `agent_can_resolve_incidents` | off | Coming with slice 3. Whether the triage agent may resolve an incident |
| `incident_allow_early_close` | off | Coming with slice 3. Whether a person may close a resolved incident before its window ends |

## Pin settings with a file

A pin file fixes environment settings from a file you deploy, such as with Ansible. The web
UI shows a pinned setting as read-only.

1. Create `pins.toml` in the core folder. Each table names one environment by its slug:

   ```toml
   [environments.production]
   autoclose_window_days = 7
   triage_model = "sonnet"
   telegram_chat_id = "-1001234567890"
   ```

2. Mount the file in the core, worker, and bot. Add these lines to `compose.override.yaml`
   in the core folder, and create the file if it does not exist:

   ```yaml
   # An override file survives upgrades, which replace compose.yaml.
   services:
     core:
       volumes:
         - ./pins.toml:/etc/ops-desk/pins.toml:ro
     worker:
       volumes:
         - ./pins.toml:/etc/ops-desk/pins.toml:ro
     bot:
       volumes:
         - ./pins.toml:/etc/ops-desk/pins.toml:ro
   ```

3. Add `OPS_DESK_PIN_FILE=/etc/ops-desk/pins.toml` to `.env`.
4. Restart the core: `docker compose up -d --wait`.
5. Open `https://ops.example.com/settings/`. Each pinned setting shows as read-only.

The comments in `compose.yaml` offer another way: uncomment its `volumes` lines. That change
is lost when an upgrade replaces `compose.yaml`, so prefer the override file.

Warning: a bad pin file stops the core from starting. An unknown key, a value of the wrong
type, or a key outside an `[environments.<slug>]` table is an error. Check the core's log with
`docker compose logs core` after each change.

The core, the worker, and the bot read the pin file once, when they start. After each
change to `pins.toml`, restart them:

```bash
docker compose restart core worker
```

If you use Telegram, restart the bot too:

```bash
docker compose --profile telegram restart core worker bot
```

`docker compose up -d` does not reload the file. It recreates a container only when its
configuration or image changes, and an edit inside `pins.toml` changes neither.
