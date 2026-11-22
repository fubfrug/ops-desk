# Slice 1 plan: alert to case to read-only triage

Slice 1 replaces alert email with cases that an agent triages, read-only, and posts to
Telegram. It changes nothing on any server. It runs in production on Floor Watch before slice 3
starts. The design is in [`../spec.md`](../spec.md).

## Done when

- A Floor Watch alert opens a case, or adds to an existing case, within 30 seconds.
- Each case has a Telegram forum topic with the agent's triage: runbook link, evidence,
  findings, and a recommendation.
- An alert without a runbook gets a draft runbook PR, linked on the case.
- You can read and comment on cases in the web UI and in Telegram.
- The agent reaches Floor Watch hosts only through the runner, with read-only credentials.
- `OpsDeskDown` and `RunnerDisconnected` alerts reach you by email.

## Decisions to make at the start

Make each decision in the first PR that needs it, and record it in an ADR:

1. **Job queue:** Procrastinate, proposed in
   [ADR 0006](../adr/0006-procrastinate-job-queue.md). Run its spike in step 1. The ADR is
   accepted only if the spike passes.
2. **Runner WebSocket:** Django Channels on the core, or a small separate ASGI endpoint.
3. **Runner language:** Python, to share the protocol models with the core, unless a reason to
   differ comes up.
4. **Repo layout:** keep the runner in its own top-level package with no imports from the
   core. That keeps a later split or open-source release cheap.

## Work, in order

Write tests first for the steps marked **test-first**.

1. **Project skeleton.** Django 6.1 with uv, ruff, pytest, and import-linter. Add a Compose file
   with the core, Postgres, and the runner. Add CI. Run the Procrastinate spike from ADR 0006.
2. **Organization, environment, and scoping.** Add the models, user roles per environment, and
   the single scoping layer. **Test-first:** no query can read across environments.
3. **Audit log.** Add an append-only audit table and a rule that every write names an actor.
   **Test-first.**
4. **Settings and pins.** Add settings stored per environment, a pin file loaded at startup,
   and read-only display of pinned keys. **Test-first.**
5. **Cases and the ticket store seam.** Add the case model, the lifecycle state machine, and
   the built-in ticket store adapter. **Test-first:** state machine transitions.
6. **Alertmanager ingestion.** Add the webhook endpoint with per-source bearer tokens,
   fingerprinting, dedup, recovery comments, reopen inside the window, linking after close,
   and autoclose. **Test-first.**
7. **Runner.** Add enrollment with a one-time token, a local key pair, the outbound WebSocket,
   a versioned protocol, the local policy file, redaction, and pause on disconnect.
   **Test-first:** policy refusal, redaction, and version window.
8. **Evidence tools.** In the runner, add PromQL queries, read-only SSH through a `ForceCommand`
   key, and Forgejo read access. In the core, expose them as MCP tools forwarded to the
   runner. Log every call on the case.
9. **Agent runtime.** Start headless Claude Code with the environment's API key and a token
   per session that has no approve scope. Enforce the concurrency limit, the per-case budget,
   and storm grouping.
10. **Triage prompt and runbook flow.** Link the `runbook_url`. If the runbook is missing,
    draft it as a PR and link the draft. Record findings and a recommendation. Slice 1 has no
    outcome handlers yet.
11. **Telegram.** Add the bot with long-polling, one forum topic per case, comments both ways,
    chat account linking with a one-time code, and email fallback.
12. **Web UI.** Add login, a case list, a case page with timeline and evidence, and a settings
    page.
13. **Health metrics.** Export core health, Telegram connection state, and runner connection
    state for Prometheus.

## Floor Watch deployment work

This work lives in the Floor Watch infrastructure repo, not in this repo. Make every change
through OpenTofu and Ansible.

1. Add `ops-1` to `hosts.yml` and create the VM with OpenTofu.
2. Write an Ansible role that deploys the Compose stack, the pin file, and the runner policy
   file. Secrets come from SOPS.
3. Create a read-only SSH key restricted by `ForceCommand`, and deploy its public half to the
   hosts.
4. Add the Alertmanager webhook receiver for `ops-desk`. Keep the Postmark email receiver for
   `page` alerts.
5. Add `runbook_url` annotations to the alert rules in `floorwatch.yml`.
6. Add `OpsDeskDown` and `RunnerDisconnected` alert rules that route to email only.
7. Add the `ops-desk` database to the dump job, with a `DatabaseDumpMissing` check.

## Not in slice 1

Outcome handlers, PR proposals other than runbook drafts, manual cases, hooks, allowlisted
actions, break-glass, the digest, and the spend cap.
