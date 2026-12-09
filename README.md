# ops-desk

[![CI](https://github.com/fubfrug/ops-desk/actions/workflows/ci.yml/badge.svg)](https://github.com/fubfrug/ops-desk/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
![Python 3.14](https://img.shields.io/badge/python-3.14-blue.svg)
![Status: early](https://img.shields.io/badge/status-early-orange.svg)

`ops-desk` is an operations ticketing service built for agents first and people second.
Monitoring opens an alert, an agent triages it with read-only tools, and a person approves
changes or takes over from a phone over Telegram. A runner inside your network holds every
credential, so the service itself never does.

You install `ops-desk` from published container images. You do not build it from source.

## What it does

- **Events become alerts.** Alertmanager posts each of its alerts to a webhook as an event.
  Repeat events join the open alert, recoveries add a comment, and quiet alerts close on their
  own.
- **An agent triages each alert.** Headless Claude Code reads the runbook, gathers evidence, and
  records findings and a recommendation. It has no right to approve anything.
- **Evidence stays read-only.** The agent can run PromQL queries, read-only SSH commands, and
  Forgejo reads, and only through the runner. Each call is logged on the alert.
- **Missing runbooks get drafted.** If an alert has no runbook, the agent opens a draft pull
  request for one and links it on the alert.
- **People stay in the loop.** Each alert gets its own Telegram forum topic, and comments flow
  both ways. Email is the fallback when Telegram is down.
- **Every write is audited.** An append-only audit log names the actor behind every change.
- **Tenants stay apart.** Organizations and environments scope every query, and each
  environment has its own approvers, settings, and Anthropic API key.

## Project status

`ops-desk` is early. Release `0.1.0` covers slice 1 of the [spec](docs/spec.md): event to alert
to read-only triage. Approved changes, allowlisted actions, and break-glass access come in later
slices. Expect breaking changes before `1.0`.

## How it fits together

```text
 your network                                   the ops-desk host
+--------------------------------+             +--------------------------------+
| Prometheus + Alertmanager  ----+-- webhook ->| core    web UI, API, webhook   |
|                                |             | worker  triage, posts, email   |
| runner  holds credentials  ----+-- wss:// -->| db      Postgres               |
|   |  reaches Prometheus,       | (outbound)  | bot     Telegram (optional) ---+--> Telegram
|   |  SSH hosts, Forgejo        |             +--------------------------------+
+---+----------------------------+
```

- The **core** stores alerts, serves the web UI and API, and takes events from Alertmanager.
- The **worker** runs triage (headless Claude Code), Telegram posts, and the email fallback.
- The **runner** runs in the monitored network. It connects out to the core over a WebSocket
  and runs each tool call that its local policy file allows.
- The **bot** long-polls Telegram. The core needs no inbound port from Telegram.

## Requirements

- A Linux host with Docker Engine 25 or later and Docker Compose 2.24 or later.
- 2 CPU cores and 2 GB of memory for the core host. The runner needs much less.
- A reverse proxy with TLS in front of the core, if anything outside the host reaches the core.

See [requirements](docs/install/requirements.md) for network paths and private images.

## Quickstart

This quickstart starts a core, enrolls a runner, and sends a test event that opens an alert.
It takes about fifteen minutes. Each step links to the guide with the details.
Replace `0.1.0` with the release you want, and `ops.example.com` with the core's host name.
To try ops-desk on one machine with no reverse proxy and no host name, use the values in
[try it on one host](docs/install/core.md#try-it-on-one-host-without-a-proxy) in step 3.

1. If the images are private, log in to GHCR first. See
   [pulling private images](docs/install/requirements.md#pull-private-images).
2. Get the deploy files for the release:

   ```bash
   git clone --depth 1 --branch v0.1.0 https://github.com/fubfrug/ops-desk.git ops-desk-src
   cp -r ops-desk-src/deploy/core ops-desk-core
   cd ops-desk-core
   ```

3. Write the `.env` file with new random secrets:

   ```bash
   cat > .env <<EOF
   OPS_DESK_VERSION=0.1.0
   DJANGO_SECRET_KEY=$(openssl rand -hex 32)
   POSTGRES_PASSWORD=$(openssl rand -hex 32)
   DJANGO_ALLOWED_HOSTS=ops.example.com
   OPS_DESK_CORE_URL=https://ops.example.com
   EOF
   chmod 600 .env
   ```

   If port 8000 is in use on this host, add `OPS_DESK_HTTP_PORT=8010` to `.env`. Then use
   port 8010 in step 5.

4. Start the core:

   ```bash
   docker compose up -d --wait
   ```

   The output shows `Container ops-desk-core-1 Healthy`. The core's `compose.yaml` fixes the
   Compose project name to `ops-desk`, so the container names start with `ops-desk-`.

5. Check the health endpoint:

   ```bash
   curl http://127.0.0.1:8000/health/
   ```

   The output is `{"status": "ok", "version": "0.1.0"}`.

6. Create an organization, an environment, and your user. Type the new password at the
   silent prompt. See [first-run setup](docs/install/first-run-setup.md):

   ```bash
   read -rs OPS_DESK_PASSWORD
   printf '%s\n' "$OPS_DESK_PASSWORD" | docker compose exec -T core python manage.py setup \
       --organization acme --organization-name Acme \
       --environment production --environment-name Production \
       --username olive --role approver --password-stdin
   unset OPS_DESK_PASSWORD
   ```

   The output ends with an enrollment token. Copy the token. It works once, for one hour.

7. Get the runner folder and set its release, core URL, and name. Run these commands in the
   folder that holds `ops-desk-src`. On a separate runner host, clone it first, as in step 2.
   See [install the runner](docs/install/runner.md):

   ```bash
   cp -r ops-desk-src/deploy/runner ops-desk-runner
   cd ops-desk-runner
   printf '%s\n' OPS_DESK_VERSION=0.1.0 OPS_DESK_CORE_URL=https://ops.example.com \
       OPS_DESK_RUNNER_NAME=site-a > .env
   ```

8. Enroll the runner. Paste the enrollment token at the silent prompt, then start the runner:

   ```bash
   read -rs OPS_DESK_ENROLLMENT_TOKEN && export OPS_DESK_ENROLLMENT_TOKEN && docker compose run --rm enroll; unset OPS_DESK_ENROLLMENT_TOKEN
   docker compose up -d runner
   ```

   The output of the first command ends with `Enrolled as runner 1 in production`.

9. Go back to the core folder and create an alert source. The output prints its bearer
   token once:

   ```bash
   docker compose exec core python manage.py create_alert_source \
       --organization acme --environment production --name alertmanager
   ```

10. Send a test alert with that token, as
    [send a test alert](docs/install/alertmanager.md#send-a-test-alert) shows. The output is
    `{"opened": [1], "updated": []}`. Sign in at `https://ops.example.com/` as `olive`. The
    alert list shows the new alert.

Next, [connect Alertmanager](docs/install/alertmanager.md) and
[add the Anthropic API key](docs/install/api-keys.md), so triage runs on each new alert.

## Install guides

| Guide | What it covers |
|---|---|
| [Requirements](docs/install/requirements.md) | Host, versions, network paths, private images |
| [Install the core](docs/install/core.md) | The core, worker, Postgres, reverse proxy |
| [First-run setup](docs/install/first-run-setup.md) | Organization, environment, user, tokens |
| [Install the runner](docs/install/runner.md) | Policy file, held credentials, enrollment |
| [Connect Alertmanager](docs/install/alertmanager.md) | Webhook receiver, labels, a test alert |
| [Telegram](docs/install/telegram.md) | Bot, supergroups with topics, account links |
| [Email fallback and metrics](docs/install/email-and-metrics.md) | SMTP, Prometheus scrape, alert rules |
| [Anthropic API keys](docs/install/api-keys.md) | One key for each environment |
| [Configuration reference](docs/install/configuration.md) | Every setting |
| [Upgrade](docs/install/upgrading.md) | Change the release |
| [Back up and restore](docs/install/backup-and-restore.md) | Postgres dumps |
| [Troubleshooting](docs/install/troubleshooting.md) | Common errors and their fixes |

## Develop ops-desk

To run the stack from source, run the checks, or read the design decisions, see
[developing ops-desk](docs/development.md). The [spec](docs/spec.md) describes the whole
design, the [decision records](docs/adr/) explain each choice, and the
[glossary](GLOSSARY.md) defines the terms.

Bug reports and ideas are welcome in [GitHub Issues](https://github.com/fubfrug/ops-desk/issues).

## Security

To report a vulnerability, do not open a public issue. See [SECURITY.md](SECURITY.md).

## License

`ops-desk` is licensed under the [Apache License 2.0](LICENSE).
