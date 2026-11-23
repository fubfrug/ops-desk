# Install the runner

> **Critical invariant:** the runner holds every credential for your network, and the core
> never sees them. Keep `config/held_credentials.toml` readable only by the runner (uid 999),
> and never commit it. See [ADR 0004](../adr/0004-runner-trust-model.md).

The runner runs on a host inside the network you monitor. It connects out to the core over a
WebSocket, and the core never connects in. When a triage session asks for evidence, the
runner checks the request against its local policy file and runs it with its own credentials.

You need an enrollment token from [first-run setup](first-run-setup.md). A token works once
and expires after one hour. To get a new one, run `create_enrollment_token` on the core host,
or sign in as an operator or approver and click **Create enrollment token** on the core's
`/runners/` page.

## Get the deploy files

1. Get the deploy files of the release the core runs. Replace `1.0.0` with that release:

   ```bash
   git clone --depth 1 --branch v1.0.0 https://github.com/fubfrug/ops-desk.git ops-desk-src
   ```

2. Copy the runner folder to where it will live, such as `/opt/ops-desk-runner`:

   ```bash
   sudo cp -r ops-desk-src/deploy/runner /opt/ops-desk-runner
   sudo chown -R "$USER" /opt/ops-desk-runner
   cd /opt/ops-desk-runner
   ```

The folder holds [`compose.yaml`](../../deploy/runner/compose.yaml),
[`.env.example`](../../deploy/runner/.env.example),
[`policy.example.toml`](../../deploy/runner/policy.example.toml), and
[`held_credentials.example.toml`](../../deploy/runner/held_credentials.example.toml). Run
every `docker compose` command in this guide from this folder.

The runner's `compose.yaml` sets the Compose project name `ops-desk-runner`. To run a second
runner on the same host, copy the folder again and pass a different project name, such as
`-p ops-desk-runner-2`, to every `docker compose` command in the second folder.

## Write the settings file

1. Copy the example settings file: `cp .env.example .env`.
2. Open `.env` in an editor.
3. Set `OPS_DESK_VERSION` to the core's release, such as `1.0.0`.
4. Set `OPS_DESK_CORE_URL` to the core's URL as this host reaches it, such as
   `https://ops.example.com`. For a test with the core on the same host, see
   [try it on one host](core.md#try-it-on-one-host-without-a-proxy).
5. Set `OPS_DESK_RUNNER_NAME` to a name for this runner, such as `site-a`.

The host in `OPS_DESK_CORE_URL` must be in the core's `DJANGO_ALLOWED_HOSTS`, or enrollment
fails with `400`. This file holds no secret.

## Write the policy file

The policy file is the runner's final word on what the core may ask for. The runner refuses
every tool call that the file does not allow. A missing file refuses everything. A malformed
file stops the runner from starting.

1. Create the config folder: `mkdir config`.
2. Copy the example policy: `cp policy.example.toml config/policy.toml`.
3. Open `config/policy.toml` in an editor.
4. Remove each tool from `allowed_tools` that you do not use.
5. Replace each example endpoint and host with your own.

The example allows every tool:

```toml
allowed_tools = ["promql", "ssh", "forgejo_read", "forgejo_pr_state", "open_runbook_pr"]

[credentials.prometheus]
endpoints = ["http://prometheus.example.internal:9090"]

# SSH is limited by exact host name, not by endpoint.
[credentials.ssh]
hosts = ["web-1.example.internal"]

[credentials.forgejo]
endpoints = ["https://git.example.internal"]

# The draft runbook PR tool may write only to these repositories, as owner/name.
[credentials.forgejo_pr]
endpoints = ["https://git.example.internal"]
repositories = ["example-org/infra"]
```

| Tool | What it does | Credential it uses |
|---|---|---|
| `promql` | Runs a PromQL query | `prometheus` |
| `ssh` | Runs a read-only command over SSH, behind a `ForceCommand` | `ssh` |
| `forgejo_read` | Reads a file from a Forgejo repository | `forgejo` |
| `forgejo_pr_state` | Reads the state of a pull request | `forgejo` |
| `open_runbook_pr` | Opens a draft runbook pull request with a signed commit | `forgejo_pr` |

A runner with no tools is valid, for example to test enrollment. Its policy file is the one
line `allowed_tools = []`, and it needs no held credentials file. The runner connects and
shows `online`, and it refuses every tool call.

For details, see [ADR 0014](../adr/0014-evidence-tool-calls-and-the-runner-policy-file.md),
[ADR 0018](../adr/0018-read-only-ssh-and-forgejo-tools.md), and
[ADR 0020](../adr/0020-draft-runbook-prs-and-merge-polling.md).

## Write the held credentials file

The held credentials file holds the secrets for each tool. The runner scrubs every secret
from its output and never logs one. A missing file means the runner holds no credentials.

1. Copy the example: `cp held_credentials.example.toml config/held_credentials.toml`.
2. Open `config/held_credentials.toml` in an editor.
3. Remove each table that you do not use.
4. Replace each placeholder in `<...>` with the real value.
5. Give the file to the runner's user and lock it:

   ```bash
   sudo chown 999 config/held_credentials.toml
   sudo chmod 600 config/held_credentials.toml
   ```

   The runner runs as uid 999. If the runner cannot read the file, it logs
   `Cannot start: cannot read /etc/ops-desk-runner/held_credentials.toml` and restarts in a
   loop. Docker Desktop ignores file ownership on bind mounts, so on macOS or Windows the
   runner reads the file without `chown`. Linux is the production target.

The file has one table for each credential:

```toml
[prometheus]
endpoint = "http://prometheus.example.internal:9090"
bearer_token = "<token>"

# For SSH, `endpoint` is the login user.
[ssh]
endpoint = "ops-desk-ro"
private_key = """<OpenSSH private key>"""
known_hosts = """<known_hosts lines for each allowed host>"""

# A Forgejo token with only the read:repository scope.
[forgejo]
endpoint = "https://git.example.internal"
token = "<token>"

# A token that may push branches and open pull requests, and the key that signs each commit.
[forgejo_pr]
endpoint = "https://git.example.internal"
token = "<token>"
signing_key = """<OpenSSH private key>"""
author_email = "<the signing key's commit email>"
```

On each SSH host, put the public half of the SSH key behind a `ForceCommand` that allows only
read-only commands. See [ADR 0018](../adr/0018-read-only-ssh-and-forgejo-tools.md).

## Enroll the runner

1. Run the enroll service with the token from first-run setup. Run this command, then paste
   the token at the silent prompt and press Enter:

   ```bash
   read -rs OPS_DESK_ENROLLMENT_TOKEN && export OPS_DESK_ENROLLMENT_TOKEN && docker compose run --rm enroll; unset OPS_DESK_ENROLLMENT_TOKEN
   ```

   The output ends with `Enrolled as runner 1 in production`. The token never lands in your
   shell history, in a file, or in the process list.

2. Start the runner:

   ```bash
   docker compose up -d runner
   ```

3. Check the runner's log:

   ```bash
   docker compose logs runner
   ```

   The output shows `Connected to the core as runner 1`.

4. Open `https://ops.example.com/runners/`. The runner shows `online`, with its protocol and
   runner versions.

The runner saves its private key, its runner ID, and the core URL in the `runner-home`
volume. Do not delete that volume: a runner without it must enroll again with a new token.

## Change the policy or credentials

The runner reads both files when it starts.

1. Edit `config/policy.toml` or `config/held_credentials.toml`.
2. Restart the runner: `docker compose restart runner`.
3. Check the log: `docker compose logs --tail 5 runner`. The output shows
   `Connected to the core as runner 1`.

## Reach a Prometheus container on another Compose network

If Prometheus runs as a container in another Compose project on the runner host, the runner
must join that project's network. Uncomment the `networks` lines in `compose.yaml` and set the
network's name. Then restart the runner with `docker compose up -d runner`.

## Next step

[Connect Alertmanager](alertmanager.md).
