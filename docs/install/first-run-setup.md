# First-run setup

> **Critical invariant:** never pass a password as a command-line argument. The setup
> commands read it from a terminal prompt, or from standard input with `--password-stdin`.
> See [ADR 0023](../adr/0023-first-run-setup-commands-and-the-command-line-actor.md).

A new core has no organizations, environments, or users. Management commands in the core
container create them. You do not need the Django admin.

| Term | Meaning |
|---|---|
| Organization | The top tenant: your company, or one client of an MSP |
| Environment | One unit of infrastructure inside an organization, such as `production` |
| Role | What a user may do in one environment: `viewer`, `operator`, or `approver` |
| Enrollment token | A one-time secret that lets one runner join one environment |
| Alert source | A bearer token that lets Alertmanager open cases in one environment |

Each runner, alert source, Telegram group, and API key belongs to one environment.

## How to run a setup command

Run every command from the core folder, such as `/opt/ops-desk-core`:

```bash
docker compose exec core python manage.py COMMAND [ARGUMENTS]
```

Each command ends with one `Next:` line that names the next step. Two things to know:

- Each command also prints `procrastinate` log lines on standard error. Ignore them, or add
  `-e DJANGO_LOG_LEVEL=WARNING` after `exec`.
- Links in `Next:` lines start with `http://localhost:8000`. Read that as your core's public
  URL, such as `https://ops.example.com`. To print the public URL instead, add
  `-e OPS_DESK_CORE_URL=https://ops.example.com` after `exec`.

## Set up with one command

The `setup` command creates an organization, an environment, and a user with a role. Then it
prints a runner enrollment token.

1. Save the new user's password in a shell variable without echoing it:

   ```bash
   read -r -s -p 'Password for olive: ' OPS_DESK_PASSWORD; echo
   ```

2. Run `setup`. Keep the `-T`: without it, the password does not reach the command.

   ```bash
   printf '%s\n' "$OPS_DESK_PASSWORD" | docker compose exec -T core python manage.py setup \
       --organization acme --organization-name Acme \
       --environment production --environment-name Production \
       --username olive --role approver --password-stdin
   ```

   The output is similar to this:

   ```text
   Created organization acme (Acme).
   Created environment acme/production (Production).
   Triage reads this environment's Anthropic API key from ANTHROPIC_API_KEY_ACME__PRODUCTION.
   Created user olive.
   Granted olive the approver role in acme/production.
   Created an enrollment token for acme/production. It works once, until 2026-11-22 21:54 UTC.
   Store this enrollment token now. It is not shown again:
   wARJKC1mPEhfzyaSjzXX9sz7_lbb2t2Ksva6_VDxMxE
   Next: on the runner host, run python -m runner enroll --core-url http://localhost:8000 --token=wARJKC1mPEhfzyaSjzXX9sz7_lbb2t2Ksva6_VDxMxE --name RUNNER-NAME
   ```

3. Copy the enrollment token. You need it within one hour to
   [install the runner](runner.md). The runner install has its own enroll command, so you
   do not run the command in the `Next:` line.
4. Clear the password variable: `unset OPS_DESK_PASSWORD`.
5. Create an alert source for Alertmanager:

   ```bash
   docker compose exec core python manage.py create_alert_source \
       --organization acme --environment production --name alertmanager
   ```

   The output is similar to this:

   ```text
   Created alert source 1 in acme/production.
   Store this bearer token now. It is not shown again:
   TACRkz7d135zJO-sBA83uefoLRnOY_M_P7PNe5iD-MY
   Next: point Alertmanager's webhook at http://localhost:8000/hooks/alertmanager/ with this token as its bearer token.
   ```

6. Store the bearer token for [Connect Alertmanager](alertmanager.md).
7. Sign in to `https://ops.example.com/` as `olive`. The audit log page opens.

You can run `setup` again safely. It reports what already exists and changes nothing, but it
prints a new enrollment token each time.

## Check what exists

Run `list_setup`. It reads only, and never prints a token:

```bash
docker compose exec core python manage.py list_setup
```

The output is similar to this:

```text
Organizations
  acme  Acme
Environments
  acme/production  Production
Users and roles
  olive  approver in acme/production
Runners
  1  site-a  acme/production  online
Alert sources
  1  alertmanager  acme/production
```

A runner's state is `never connected`, `online`, `offline`, or `revoked`. If a section is
empty, a `Next:` line names the command that fills it.

## Run the steps one at a time

Use these commands to add a second environment or another user, or when you want each step
on its own.

| Command | Arguments | Run it again? |
|---|---|---|
| `create_organization` | `--slug`, `--name` | Safe. An existing slug is reported and not changed |
| `create_environment` | `--organization`, `--slug`, `--name` | Safe, as above |
| `grant_role` | `--organization`, `--environment`, `--username`, `--role`, optional `--email`, optional `--password-stdin` | Safe. An existing user keeps their password. A different role replaces the old one |
| `create_enrollment_token` | `--organization`, `--environment` | Each run makes a new token that works once, for one hour |
| `create_alert_source` | `--organization`, `--environment`, `--name` | Each run makes a new source and token |
| `list_setup` | none | Reads only |

The roles are:

| Role | May do |
|---|---|
| `viewer` | Read cases, the audit log, and settings |
| `operator` | Everything a viewer may, plus comment, resolve, change settings, and create tokens |
| `approver` | Everything an operator may. Approving changes is reserved for this role, but no release has that feature yet |

A user holds one role in each environment. Run `grant_role` once for each environment the
user needs.

### Example: add a staging environment and a viewer

1. Create the environment:

   ```bash
   docker compose exec core python manage.py create_environment \
       --organization acme --slug staging --name Staging
   ```

   The output starts with `Created environment acme/staging (Staging).`

2. Grant a new user the viewer role. The command asks for the password twice, so leave out
   `-T`:

   ```bash
   docker compose exec core python manage.py grant_role \
       --organization acme --environment staging --username sam --role viewer
   ```

   The output ends with `Granted sam the viewer role in acme/staging.`

## Next step

[Install the runner](runner.md).
