# Troubleshooting

Each section starts with what you see. Run the commands from the core folder or the runner
folder, as the section says.

## Find the logs

| Part | Command | Run it in |
|---|---|---|
| Core | `docker compose logs --tail 50 core` | The core folder |
| Worker | `docker compose logs --tail 50 worker` | The core folder |
| Bot | `docker compose logs --tail 50 bot` | The core folder |
| Postgres | `docker compose logs --tail 50 db` | The core folder |
| Runner | `docker compose logs --tail 50 runner` | The runner folder |

The worker logs a line for each periodic job every minute. To find problems, filter for
`ERROR` and `WARNING`: `docker compose logs worker | grep -E 'ERROR|WARNING'`.

## Compose refuses to start: `required variable ... is missing a value`

```text
required variable DJANGO_SECRET_KEY is missing a value: Set DJANGO_SECRET_KEY in .env to a long random value
```

A required setting is empty. Set it in `.env` in the same folder as `compose.yaml`. The
required core settings are `OPS_DESK_VERSION`, `DJANGO_SECRET_KEY`, `POSTGRES_PASSWORD`,
`DJANGO_ALLOWED_HOSTS`, and `OPS_DESK_CORE_URL`. If the value is in `.env` and Compose still reports it, check that you
run `docker compose` in that folder.

## `docker compose pull` fails: `denied` or `unauthorized`

The host is not logged in to GHCR, or the token lacks the `read:packages` scope. Log in as in
[pull private images](requirements.md#pull-private-images).

If the error is `manifest unknown`, the release in `OPS_DESK_VERSION` does not exist. Write it
without the `v`: `1.0.0`, not `v1.0.0`.

## The core answers `400 Bad Request`

The request's host name is not in `DJANGO_ALLOWED_HOSTS`. The core answers `400` with an HTML
page and logs `Invalid HTTP_HOST header`.

1. Find the host name that the client uses, such as `ops.example.com`.
2. Add the host name to `DJANGO_ALLOWED_HOSTS` in the core's `.env`, separated by a comma.
3. Restart the core: `docker compose up -d --wait`.

The same fault makes a runner's enrollment fail with `core refused enrollment: HTTP 400`. The
host in the runner's `OPS_DESK_CORE_URL` must be in the core's `DJANGO_ALLOWED_HOSTS`.

## Sign-in fails with `403 Forbidden`

The browser's origin does not match `OPS_DESK_CORE_URL`, so Django's CSRF check refuses the
form. The core logs `Origin checking failed - https://ops.example.com does not match any
trusted origins`.

1. Find the URL in the browser's address bar, such as `https://ops.example.com`.
2. Set `OPS_DESK_CORE_URL` in the core's `.env` to that scheme and host.
3. Restart the core: `docker compose up -d --wait`.

## The runner restarts with `cannot read`

```text
[CRITICAL] runner: Cannot start: cannot read /etc/ops-desk-runner/held_credentials.toml. The runner runs as uid 999. ...
```

The runner runs as uid 999 and cannot read the credentials file. In the runner folder:

1. Give the file to uid 999: `sudo chown 999 config/held_credentials.toml`.
2. Lock the file: `sudo chmod 600 config/held_credentials.toml`.
3. Restart the runner: `docker compose restart runner`.

The log shows `Connected to the core as runner 1`.

## Enrollment fails

| Message | Cause | Fix |
|---|---|---|
| `Pass OPS_DESK_ENROLLMENT_TOKEN=<token> before the command` | No token in the shell | Run `OPS_DESK_ENROLLMENT_TOKEN='TOKEN' docker compose run --rm enroll` |
| `Set OPS_DESK_CORE_URL in .env` or `Set OPS_DESK_RUNNER_NAME in .env` | A setting is empty | Set it in the runner's `.env` |
| `enrollment token is invalid, used, or expired` | The token was used, is older than one hour, or was copied wrong | Make a new token with `create_enrollment_token` on the core host |
| `core refused enrollment: HTTP 400` | The core URL's host is not in `DJANGO_ALLOWED_HOSTS` | See [the core answers 400](#the-core-answers-400-bad-request) |
| `cannot reach the core at ...` | DNS, a firewall, or a wrong URL | Check `curl https://ops.example.com/health/` from the runner host |
| `error: argument --token: expected one argument` | The token starts with `-` and was passed as `--token TOKEN` | Write `--token=TOKEN`, with the `=` |

The last row applies when you run `python -m runner enroll` by hand. The `enroll` service in
the runner's `compose.yaml` already uses `--token=`.

## The runner shows `offline`

1. Check the runner's log in the runner folder: `docker compose logs --tail 20 runner`.
2. If the log shows `The core refused this runner: revoked`, the runner was revoked. Enroll it
   again with a new token.
3. If the log shows connection errors, check that the reverse proxy passes WebSocket upgrades
   to `/runner/connect/`. See [put a reverse proxy in front](core.md#put-a-reverse-proxy-in-front).
4. If the log shows `No runner identity`, the `runner-home` volume is gone. Enroll again.

## A setup command with `--password-stdin` hangs or fails

You piped the password into `docker compose exec` without `-T`. Without `-T`, Compose may
attach a terminal, and the password does not reach the command. Add `-T` after `exec`:

```bash
printf '%s\n' "$OPS_DESK_PASSWORD" | docker compose exec -T core python manage.py grant_role \
    --organization acme --environment production --username olive --role operator --password-stdin
```

Without `--password-stdin`, leave out `-T`, so the command can ask for the password at the
terminal.

## Setup commands print `procrastinate` log lines

The lines are normal startup logs on standard error. To hide them, add
`-e DJANGO_LOG_LEVEL=WARNING` after `docker compose exec`.

## Triage fails: `the environment has no Anthropic API key`

The worker found no `ANTHROPIC_API_KEY_<ORGANIZATION>__<ENVIRONMENT>` line for the case's
environment. The case moves to `awaiting-human`.

1. Check the variable name. `create_environment` prints it, and
   [Anthropic API keys](api-keys.md#name-the-variable) explains the pattern.
2. Add the line to `agent-keys.env` in the core folder.
3. Recreate the worker: `docker compose up -d worker`. `docker compose restart` does not read
   the file again.

## Nothing appears in Telegram

1. Check that the bot runs: `docker compose --profile telegram ps bot`. If the log shows
   `Messaging is off. Set TELEGRAM_BOT_TOKEN.`, set the token in `.env`.
2. Check the environment's `telegram_chat_id` on `https://ops.example.com/settings/`. An empty
   value posts nothing, and the worker logs a warning.
3. Check that the bot is an admin of the supergroup with the **Manage Topics** right.
4. Check that topics are on in the supergroup's settings.
5. Check the worker's log for errors from `api.telegram.org`.

## `/metrics/` answers `404`

`METRICS_TOKEN` is empty. Set it in `.env` and restart the core with
`docker compose up -d --wait core`. A `401` means Prometheus sends a different token.

## The core cannot reach Postgres after a password change

Postgres keeps the password from its first start. A new `POSTGRES_PASSWORD` in `.env` does not
change it. Put the old password back in `.env`, or change the password inside Postgres to
match `.env`:

1. Open `psql` in the database container:
   `docker compose exec db psql --username=ops_desk --dbname=ops_desk`.
2. Type `\password ops_desk` and press Enter.
3. Type the password from `.env` twice. `psql` does not echo it.
4. Type `\q` to leave `psql`.
5. Restart the core: `docker compose up -d --wait`.
