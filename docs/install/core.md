# Install the core

> **Critical invariant:** never commit `.env` or `agent-keys.env`, and keep both readable only
> by you. They hold the deployment's secrets. See [configuration](configuration.md).

The core install is one Compose project with three services: `core` (web UI, API, webhook,
and runner WebSocket), `worker` (the job queue), and `db` (Postgres 18). A fourth service,
`bot`, runs Telegram and starts only when you ask for it. All of them run the published core
image, pinned by `OPS_DESK_VERSION`.

Before you start, do the checks in [requirements](requirements.md).

## Get the deploy files

1. Get the deploy files of the release you install. Replace `1.0.0` with that release:

   ```bash
   git clone --depth 1 --branch v1.0.0 https://github.com/fubfrug/ops-desk.git ops-desk-src
   ```

2. Copy the core folder to where it will live, such as `/opt/ops-desk-core`:

   ```bash
   sudo cp -r ops-desk-src/deploy/core /opt/ops-desk-core
   sudo chown -R "$USER" /opt/ops-desk-core
   cd /opt/ops-desk-core
   ```

The folder holds [`compose.yaml`](../../deploy/core/compose.yaml),
[`.env.example`](../../deploy/core/.env.example), and
[`agent-keys.env.example`](../../deploy/core/agent-keys.env.example). Run every
`docker compose` command in this guide from this folder.

## Write the settings file

1. Copy the example settings file:

   ```bash
   cp .env.example .env
   chmod 600 .env
   ```

2. Make two secrets. Run this command two times, and keep each output:

   ```bash
   openssl rand -hex 32
   ```

3. Open `.env` in an editor.
4. Set `OPS_DESK_VERSION` to the release, such as `1.0.0`.
5. Set `DJANGO_SECRET_KEY` to the first secret.
6. Set `POSTGRES_PASSWORD` to the second secret.
7. Set `DJANGO_ALLOWED_HOSTS` to the core's public host name, such as `ops.example.com`.
   Separate more than one name with commas.
8. Set `OPS_DESK_CORE_URL` to the core's public URL, such as `https://ops.example.com`.
   Use the URL that browsers and runners use, through the reverse proxy.

The five values above are required. Compose refuses to start while one is empty, and names
it. Every other setting is optional and is described in `.env.example` and the
[configuration reference](configuration.md).

Warning: set `POSTGRES_PASSWORD` before the first start. Postgres stores the first value in
its volume, and a later change in `.env` locks the core out of the database.

## Start the core

1. Start the services:

   ```bash
   docker compose up -d --wait
   ```

   The core runs the database migrations each time it starts. The output shows
   `Container ops-desk-core-1 Healthy`.

2. Check the health endpoint:

   ```bash
   curl http://127.0.0.1:8000/health/
   ```

   The output is `{"status": "ok", "version": "1.0.0"}`, with your release.

3. Check the services:

   ```bash
   docker compose ps
   ```

   The output lists `core`, `db`, and `worker`, each `Up`. `core` and `db` show `(healthy)`.

The core listens on `127.0.0.1:8000` on the host. To change that, set `OPS_DESK_BIND_ADDRESS`
and `OPS_DESK_HTTP_PORT` in `.env`.

### Compose project name

The core's `compose.yaml` sets the Compose project name `ops-desk`. Container names, such as
`ops-desk-core-1`, and the default network, `ops-desk_default`, start with it. Two cores on
one host would share the name and replace each other. To run a second core on the same host:

1. Pick a project name for the second core, such as `ops-desk-test`.
2. Pass `-p ops-desk-test` to every `docker compose` command in the second core's folder.
3. Set a different `OPS_DESK_HTTP_PORT` in the second core's `.env`.

The container names then start with `ops-desk-test-` instead of `ops-desk-`.

## Try it on one host without a proxy

Use this section to test ops-desk on one machine, with the core and the runner on the same
host. Plain `http` is fine for a test: the runner then connects with `ws://`, not `wss://`,
and the sign-in cookies are not limited to HTTPS. Do not use these values in production.

The runner runs in its own container, where `127.0.0.1` is the runner itself. So the core URL
must be an address that a container can use to reach the host:

| Host | `OPS_DESK_CORE_URL` | `DJANGO_ALLOWED_HOSTS` | Also set |
|---|---|---|---|
| Docker Desktop (macOS, Windows) | `http://host.docker.internal:8000` | `host.docker.internal` | Nothing |
| Linux | `http://192.0.2.10:8000`, with the host's own address | `192.0.2.10` | `OPS_DESK_BIND_ADDRESS=192.0.2.10` |

Warning: on Linux, the core then answers plain HTTP to every host that can reach that
address. Test only on a network you trust.

1. Put the values from the table in the core's `.env`. If you changed `OPS_DESK_HTTP_PORT`,
   use that port in `OPS_DESK_CORE_URL`.
2. Start the core: `docker compose up -d --wait`.
3. On Docker Desktop, sign in from a browser on the host at `http://127.0.0.1:8000/`. Compose
   always allows `127.0.0.1`.
4. On Linux, sign in at the core URL, such as `http://192.0.2.10:8000/`. Use that address
   instead of `127.0.0.1` in every `curl` command too, because the core no longer listens on
   `127.0.0.1`.
5. In the runner's `.env`, set `OPS_DESK_CORE_URL` to the same core URL.

Skip [put a reverse proxy in front](#put-a-reverse-proxy-in-front).

## Put a reverse proxy in front

The core serves plain HTTP. Put a reverse proxy with TLS in front of it. The proxy must:

- send `ops.example.com` to `127.0.0.1:8000`;
- pass WebSocket upgrades, because the runner connects to `/runner/connect/` over a WebSocket;
- send the `X-Forwarded-Proto` header, so the core knows the request came over HTTPS.

Sign-in through the proxy works with no more settings. The core trusts the origin of
`OPS_DESK_CORE_URL`, so the browser's `https` origin passes Django's CSRF check. An `https`
core URL also makes the sign-in cookies HTTPS-only.

### Let the core trust the proxy's headers

This step is optional. By default the core trusts forwarded headers only from `127.0.0.1`
inside its own container. A proxy on the host reaches the core from the Docker network's
gateway, so the core ignores its `X-Forwarded-Proto` and `X-Forwarded-For`. The core then
sees each request as plain HTTP from the proxy's address. To make the core log the real
client address and see the request as HTTPS, tell the core which proxy to trust:

1. Find the address that the proxy's requests come from. If the proxy runs on this host, run
   this command in the core folder:

   ```bash
   docker inspect --format '{{range .NetworkSettings.Networks}}{{.Gateway}}{{end}}' \
       "$(docker compose ps --quiet core)"
   ```

   The output is an address such as `172.18.0.1`.

2. Open `.env` in an editor.
3. Set `OPS_DESK_TRUSTED_PROXIES` to that address, such as `172.18.0.1`. A network such as
   `172.18.0.0/16` also works. Separate more than one entry with commas.
4. Restart the core: `docker compose up -d --wait`.

Warning: do not set `OPS_DESK_TRUSTED_PROXIES=*` while other hosts can reach the core's port.
Any client could then forge its address and scheme. `*` is safe only while
`OPS_DESK_BIND_ADDRESS` is `127.0.0.1`.

### Caddy example

Caddy gets a certificate on its own and passes WebSocket upgrades and `X-Forwarded-Proto` by
default:

```text
ops.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

### nginx example

nginx needs the WebSocket upgrade headers and a long read timeout for the runner's link:

```nginx
server {
    listen 443 ssl;
    server_name ops.example.com;
    # ssl_certificate and ssl_certificate_key go here.

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_read_timeout 1h;
    }
}
```

Check the proxy from another host:

```bash
curl https://ops.example.com/health/
```

The output is `{"status": "ok", "version": "1.0.0"}`. If the output is `400 Bad Request`, the
host name is missing from `DJANGO_ALLOWED_HOSTS`. See
[troubleshooting](troubleshooting.md#the-core-answers-400-bad-request).

## Optional parts

| Part | How to turn it on | Guide |
|---|---|---|
| Telegram bot | Set `TELEGRAM_BOT_TOKEN`, then `docker compose --profile telegram up -d` | [Telegram](telegram.md) |
| Agent triage | Write `agent-keys.env` | [Anthropic API keys](api-keys.md) |
| Email fallback | Set `FALLBACK_EMAIL_TO` and the `EMAIL_*` settings | [Email fallback and metrics](email-and-metrics.md) |
| Metrics | Set `METRICS_TOKEN` | [Email fallback and metrics](email-and-metrics.md) |
| Pin file | Mount `pins.toml` and set `OPS_DESK_PIN_FILE` | [Configuration reference](configuration.md#pin-settings-with-a-file) |

## Next step

[First-run setup](first-run-setup.md).
