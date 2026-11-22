# Anthropic API keys

> **Critical invariant:** never store an API key in the database, a tracked file, or a log.
> Keys live only in `agent-keys.env` on the core host. See
> [ADR 0022](../adr/0022-per-environment-anthropic-api-keys.md).

Triage runs headless Claude Code in the worker. Each environment uses its own Anthropic API
key, so each environment's usage is billed and limited on its own. Only the worker reads the
keys.

If an environment has no key, its triage records a failed session and moves the case to
`awaiting-human`. Cases still open, and people can still work them.

## Name the variable

Each key is one variable named `ANTHROPIC_API_KEY_<ORGANIZATION>__<ENVIRONMENT>`:

1. Write the organization slug and the environment slug in upper case.
2. Change each character that is not a letter or a digit to `_`.
3. Join the two with `__` (two underscores).

| Organization | Environment | Variable |
|---|---|---|
| `acme` | `production` | `ANTHROPIC_API_KEY_ACME__PRODUCTION` |
| `example-org` | `staging` | `ANTHROPIC_API_KEY_EXAMPLE_ORG__STAGING` |
| `acme` | `site-2` | `ANTHROPIC_API_KEY_ACME__SITE_2` |

`create_environment` and `setup` print the variable name for each new environment:
`Triage reads this environment's Anthropic API key from ANTHROPIC_API_KEY_ACME__PRODUCTION.`

If two environments map to the same name, such as `example-org` and `example_org`, neither
gets a key. Each triage fails and names the clash. Rename one slug.

## Add a key

1. Create a key in the [Anthropic Console](https://console.anthropic.com/) for the
   environment.
2. Go to the core folder, such as `/opt/ops-desk-core`.
3. If `agent-keys.env` does not exist, create it from the example:

   ```bash
   cp agent-keys.env.example agent-keys.env
   chmod 600 agent-keys.env
   ```

4. Open `agent-keys.env` in an editor.
5. Add one line for the environment, such as `ANTHROPIC_API_KEY_ACME__PRODUCTION=<key>`.
6. Restart the worker:

   ```bash
   docker compose up -d worker
   ```

   The output shows `Container ops-desk-worker-1 Started`.

Compose reads `agent-keys.env` only when it creates the worker container. `docker compose
restart worker` does not pick up a change. Use `docker compose up -d worker`.

## Check that triage runs

1. Send a [test alert](alertmanager.md#send-a-test-alert) with a new `fingerprint` value.
2. Follow the worker's log:

   ```bash
   docker compose logs --follow worker
   ```

   The output shows `Starting job triage_case` for the new case, and no line that says
   `the environment has no Anthropic API key`.

3. Open the case page. It shows the agent session and its triage result.

## Change the agent session limit

At most 2 agent sessions run at once in the whole deployment, across every environment. A
triage that finds every slot taken waits for one to free.

1. Open `.env` in the core folder.
2. Set `OPS_DESK_MAX_CONCURRENT_AGENT_SESSIONS` to the new limit, such as `3`. The limit
   must be at least 1.
3. Restart the worker: `docker compose up -d worker`.

Each environment also has budget settings on `https://ops.example.com/settings/`:
`case_token_budget`, `case_time_budget_minutes`, and `triage_model`. See the
[configuration reference](configuration.md#settings-in-the-web-ui).

## Next step

[Turn on Telegram](telegram.md).
