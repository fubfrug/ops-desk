# Email fallback and metrics

> **Critical invariant:** route the `OpsDeskDown` and `RunnerDisconnected` alerts around
> `ops-desk`, such as straight to email. When `ops-desk` is down, it cannot tell you so. See
> [ADR 0016](../adr/0016-email-fallback-and-health-metrics.md).

Both features are optional, and both stay off until you set them in the core's `.env`.

- The **email fallback** sends a `page` alert opening or reopening to email when Telegram
  cannot be reached. Silent posts, such as comments, are not emailed.
- **Metrics** at `/metrics/` let Prometheus watch the core, its database, the Telegram link,
  and each runner.

## Turn on the email fallback

You need an SMTP server or provider that accepts mail from the core host.

1. Open `.env` in the core folder.
2. Set `FALLBACK_EMAIL_TO` to one or more addresses, separated by commas.
3. Set `EMAIL_HOST` and `EMAIL_PORT` to your SMTP server. The default port is `587`.
4. If the server needs a login, set `EMAIL_HOST_USER` and `EMAIL_HOST_PASSWORD`.
5. Set `DEFAULT_FROM_EMAIL` to an address the server may send from.
6. If the server does not use STARTTLS, set `EMAIL_USE_TLS=false`.
7. Restart the worker: `docker compose up -d worker`.

For example:

```bash
FALLBACK_EMAIL_TO=oncall@example.com,ops-lead@example.com
EMAIL_HOST=smtp.example.com
EMAIL_PORT=587
EMAIL_HOST_USER=ops-desk@example.com
EMAIL_HOST_PASSWORD=<SMTP password>
DEFAULT_FROM_EMAIL=ops-desk@example.com
```

Check the SMTP settings by sending one message from the worker:

```bash
docker compose exec worker python manage.py sendtestemail oncall@example.com
```

The message "Test email from ..." arrives at `oncall@example.com`. If the command fails, the
last line of its traceback names the problem, such as `ConnectionRefusedError` for a wrong
host or port, or `SMTPAuthenticationError` for a refused login.

The worker retries a failed send up to 5 times over about 10 minutes.

## Turn on metrics

1. Make a token: `openssl rand -hex 32`.
2. Open `.env` in the core folder.
3. Set `METRICS_TOKEN` to the token.
4. Restart the core: `docker compose up -d --wait core`.
5. Check the endpoint on the core host:

   ```bash
   curl --silent --header @<(printf 'Authorization: Bearer %s\n' "$(grep '^METRICS_TOKEN=' .env | cut -d= -f2-)") \
       http://127.0.0.1:8000/metrics/
   ```

   The output contains `ops_desk_up 1` and `ops_desk_database_up 1`.

Without a token, `/metrics/` answers `404`. With a wrong token, it answers `401`.

| Metric | Labels | Meaning |
|---|---|---|
| `ops_desk_up` | none | 1 whenever the core answers a scrape |
| `ops_desk_database_up` | none | 1 if the core can query Postgres |
| `ops_desk_chat_connected` | `provider` | 1 if the last Telegram poll or post worked |
| `ops_desk_chat_last_connected_timestamp_seconds` | `provider` | Unix time of the last Telegram success |
| `ops_desk_runner_connected` | `environment`, `runner`, `runner_id` | 1 if the runner is online |
| `ops_desk_runner_protocol_version` | `environment`, `runner`, `runner_id` | The protocol version of the runner's last connect |

## Scrape the core with Prometheus

The example scrape job is [`deploy/prometheus/scrape.example.yml`](../../deploy/prometheus/scrape.example.yml).

1. Save the metrics token in a file that only Prometheus can read, such as
   `/etc/prometheus/secrets/ops-desk-metrics-token`.
2. Add the job under `scrape_configs:` in `prometheus.yml`:

   ```yaml
   scrape_configs:
     - job_name: ops-desk
       metrics_path: /metrics/
       scheme: https
       authorization:
         type: Bearer
         credentials_file: /etc/prometheus/secrets/ops-desk-metrics-token
       static_configs:
         - targets: ["ops.example.com"]
   ```

3. Keep `job_name: ops-desk`. The alert rules below match `job="ops-desk"`.
4. Check the file: `promtool check config prometheus.yml`. The output ends with `SUCCESS`.
5. Reload Prometheus.
6. Open the Prometheus **Targets** page. The `ops-desk` target shows `UP`.

## Add the alert rules

The example rules are
[`deploy/prometheus/ops-desk-alerts.example.yml`](../../deploy/prometheus/ops-desk-alerts.example.yml).

| Alert | Fires when | After |
|---|---|---|
| `OpsDeskDown` | The core does not answer scrapes, or cannot query Postgres | 2 minutes |
| `RunnerDisconnected` | A runner that is not revoked is offline | 5 minutes |

1. Copy the file next to `prometheus.yml`, such as `/etc/prometheus/rules/ops-desk-alerts.yml`.
2. Add the file under `rule_files:` in `prometheus.yml`.
3. Check the rules: `promtool check rules /etc/prometheus/rules/ops-desk-alerts.yml`. The
   output ends with `SUCCESS: 2 rules found`.
4. Reload Prometheus.
5. In Alertmanager, route these two alerts to email or another channel, not to `ops-desk`:

   ```yaml
   route:
     routes:
       - matchers: ['alertname=~"OpsDeskDown|RunnerDisconnected"']
         receiver: email-oncall
   ```

   Put this route above the routes that send alerts to `ops-desk`.

A Telegram outage shows as `ops_desk_chat_connected == 0`. Do not alert on
`absent(ops_desk_chat_connected)`: the metric has no sample until the first poll or post, and
none while Telegram is off.

## Next step

Your install is complete. See the [configuration reference](configuration.md) for every
setting, and [upgrading](upgrading.md) for new releases.
