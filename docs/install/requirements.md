# Requirements

`ops-desk` has two parts that you install on different hosts. The core runs on one host that
your team and the runner can reach. The runner runs inside the network that you monitor.

## Hosts

| | Core host | Runner host |
|---|---|---|
| Operating system | Linux, `amd64` or `arm64` | Linux, `amd64` or `arm64` |
| CPU | 2 cores | 1 core |
| Memory | 2 GB | 256 MB |
| Disk | 10 GB for images and Postgres, plus room for alert history | 2 GB for the image |
| Runs | `core`, `worker`, `db` (Postgres 18), and the optional `bot` | `runner` |

These sizes are starting points, not measured limits. Each agent session is a Claude Code
process in the worker. The worker runs at most 2 at once by default. Watch the worker's memory
before you raise `OPS_DESK_MAX_CONCURRENT_AGENT_SESSIONS`.

## Software

| Software | Version | Check it with |
|---|---|---|
| Docker Engine | 25 or later | `docker version --format '{{.Server.Version}}'` |
| Docker Compose plugin | 2.24 or later | `docker compose version --short` |
| `git` | Any | `git --version` |
| `openssl` | Any, to make secrets | `openssl version` |

Compose 2.24 is the first version that reads an optional `env_file`, which the core's
`compose.yaml` uses for `agent-keys.env`.

You also need a reverse proxy with TLS in front of the core, such as Caddy, nginx, or
Traefik, if anything outside the core host reaches the core. The core serves only plain HTTP.

## Network paths

Every connection below starts on the left side. Nothing connects in to the runner.

| From | To | Port | What for |
|---|---|---|---|
| Alertmanager | Core (through the reverse proxy) | 443 | Alert webhooks to `/hooks/alertmanager/` |
| Runner | Core (through the reverse proxy) | 443 | A long-lived WebSocket to `/runner/connect/` |
| Your browser | Core (through the reverse proxy) | 443 | The web UI |
| Worker | `api.anthropic.com` | 443 | Agent triage sessions |
| Worker and bot | `api.telegram.org` | 443 | Telegram posts and long polls, only if you turn Telegram on |
| Worker | Your SMTP server | 587 by default | The email fallback, only if you turn it on |
| Prometheus | Core (through the reverse proxy) | 443 | Scrapes `/metrics/`, only if you turn metrics on |
| Runner | Prometheus, SSH hosts, Forgejo in your network | Their ports | The tool calls its policy file allows |
| Both hosts | `ghcr.io` | 443 | Image pulls |

The reverse proxy must pass WebSocket upgrades, or the runner cannot connect.

## Pull private images

The images live at `ghcr.io/fubfrug/ops-desk-core` and `ghcr.io/fubfrug/ops-desk-runner`. If
the packages are private, each host must log in to GHCR before it can pull them.

1. Open GitHub, then **Settings > Developer settings > Personal access tokens > Tokens
   (classic)**.
2. Create a token with only the `read:packages` scope.
3. Save the token in a file that only you can read, such as `~/.ghcr-token`.
4. Log in on each host. Replace `USERNAME` with the GitHub user that owns the token:

   ```bash
   docker login ghcr.io --username USERNAME --password-stdin < ~/.ghcr-token
   ```

   The output is `Login Succeeded`.

5. Check that the host can pull an image:

   ```bash
   docker pull ghcr.io/fubfrug/ops-desk-core:0.1.0
   ```

   The output ends with `Status: Downloaded newer image for ghcr.io/fubfrug/ops-desk-core:0.1.0`.

The deploy files are in the same GitHub repository. If the repository is private, `git clone`
also needs a GitHub login on the host, such as `gh auth login` or an SSH key.

## Pick a release

Each release is a `vMAJOR.MINOR.PATCH` tag in the repository. The first release is `v0.1.0`. The image tag is the same
version without the `v`. List the releases:

```bash
git ls-remote --tags https://github.com/fubfrug/ops-desk.git 'v*'
```

Install the core and the runner at the same release. Avoid the `latest` tag: an install that
names its version upgrades only when you choose.

## Next step

[Install the core](core.md).
