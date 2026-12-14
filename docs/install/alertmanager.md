# Connect Alertmanager

Alertmanager sends alerts to the core's webhook at `/hooks/alertmanager/`. ops-desk calls
each Alertmanager alert that starts firing or resolves an event. A firing event opens an alert
in ops-desk, or adds a comment to the open alert with the same fingerprint. A resolved event
adds a recovery comment.

Each alert source belongs to one environment. Give each environment its own Alertmanager
receiver with its own bearer token.

## Add a receiver

You need the bearer token that `create_alert_source` printed in
[first-run setup](first-run-setup.md). To make a new one, run `create_alert_source` again.

1. Save the bearer token in a file that only Alertmanager can read, such as
   `/etc/alertmanager/secrets/ops-desk-acme-production`.
2. Add a receiver to `alertmanager.yml`:

   ```yaml
   receivers:
     - name: ops-desk-acme-production
       webhook_configs:
         - url: https://ops.example.com/hooks/alertmanager/
           # Resolved events add a recovery comment to the alert.
           send_resolved: true
           http_config:
             authorization:
               type: Bearer
               credentials_file: /etc/alertmanager/secrets/ops-desk-acme-production
   ```

3. Add a route that sends the environment's alerts to that receiver. This example matches a
   label `env="production"`. Use whatever label tells your environments apart:

   ```yaml
   route:
     routes:
       - matchers: ['env="production"']
         receiver: ops-desk-acme-production
         # Keep the other routes running, such as your email route.
         continue: true
   ```

4. Check the file: `amtool check-config alertmanager.yml`. The output ends with `SUCCESS`.
5. Reload Alertmanager, for example with `curl -X POST http://localhost:9093/-/reload`.

Do not route the `OpsDeskDown` and `RunnerDisconnected` alerts to `ops-desk`. When `ops-desk`
is down, it cannot tell you so. See [email fallback and metrics](email-and-metrics.md).

## Labels and annotations that ops-desk reads

| Field | Kind | Required | What ops-desk does with it |
|---|---|---|---|
| `alertname` | Label | Yes | Part of the fingerprint and the default alert title |
| `instance` | Label | No | The host part of the fingerprint. Change the label name with the `alert_host_label` setting |
| `service` | Label | No | The service part of the fingerprint. Change the label name with the `alert_service_label` setting |
| `severity` | Label | No | `page` rings the phone when the alert opens or reopens. Any other value, such as `ticket`, posts silently |
| `summary` | Annotation | No | The alert title. Without it, the title is `alertname` |
| `runbook_url` | Annotation | No | Shown on the alert and given to the agent, which reads the runbook through the runner's `forgejo_read` tool. If the link is dead, the agent can open a draft runbook pull request |

The fingerprint is `alertname`, host, and service together. Repeat alerts with the same
fingerprint add comments to one alert instead of opening new ones.

To use a different host label, such as `host`, change the environment's `alert_host_label`
setting to `host` on `https://ops.example.com/settings/`.

An alert rule that gives `ops-desk` everything it reads:

```yaml
- alert: NginxDown
  expr: up{job="nginx"} == 0
  for: 2m
  labels:
    severity: page
    service: nginx
  annotations:
    summary: "nginx is down on {{ $labels.instance }}"
    runbook_url: "https://git.example.internal/acme/infra/src/branch/main/runbooks/nginx-down.md"
```

## Send a test alert

Send one alert by hand to check the token and the path. Run this on any host that can reach
the core.

1. Put the bearer token in a shell variable without echoing it:

   ```bash
   read -r -s -p 'Alert source token: ' OPS_DESK_ALERT_TOKEN; echo
   ```

2. Send the test alert:

   ```bash
   curl --silent --show-error https://ops.example.com/hooks/alertmanager/ \
       --header @<(printf 'Authorization: Bearer %s\n' "$OPS_DESK_ALERT_TOKEN") \
       --header 'Content-Type: application/json' \
       --data '{
         "version": "4", "status": "firing",
         "alerts": [{
           "status": "firing",
           "labels": {"alertname": "OpsDeskTestAlert", "instance": "web-1.example.internal",
                      "service": "nginx", "severity": "ticket"},
           "annotations": {"summary": "Test alert from the install guide"},
           "startsAt": "2026-01-01T00:00:00Z",
           "fingerprint": "0000000000000001"
         }]
       }'
   ```

   The output is `{"opened": [1], "updated": []}`. The number is the new alert's ID.

3. Open `https://ops.example.com/alerts/`. The alert "Test alert from the install guide" is in
   the list.
4. Clear the variable: `unset OPS_DESK_ALERT_TOKEN`.

The worker starts triage on the new alert at once. If the environment has no Anthropic API
key yet, the alert moves to `awaiting-human` and its page shows a failed agent session. That is
expected until you add [the API key](api-keys.md).

If the output is `{"error": "invalid token"}`, the token is wrong or belongs to a deleted
source. Create a new one with `create_alert_source`.

## Next step

[Give each environment its Anthropic API key](api-keys.md).
