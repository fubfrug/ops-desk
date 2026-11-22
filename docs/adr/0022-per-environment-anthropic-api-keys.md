# ADR 0022: Each environment's Anthropic API key comes from its own environment variable

> **Critical invariant:** an API key never goes into the database, a tracked file, a log, or
> a `repr`. Only the environment's own agent session gets its key.

Status: accepted, 2026-11-22. Supersedes the API key bullet of
[ADR 0019](0019-agent-sessions-and-triage.md).

## Context

Story 55 says triage runs headless Claude Code "with the environment's own API key". Slice 1
first read one key for the whole deployment from `ANTHROPIC_API_KEY`. The operator decided
on 2026-11-22 that each environment gets its own key, so each environment's spend lands on
its own Anthropic account and a leaked key affects one environment.

## Decision

- **One environment variable per environment: `ANTHROPIC_API_KEY_<SLUG>`.** The slug is
  upper-cased, and every character that is not a letter or a digit becomes `_`.
  `ops_desk.agents.api_keys.api_key_for(environment)` reads it when a session starts, so a
  key change needs a worker restart and nothing else.

  | Environment slug | Variable |
  |---|---|
  | `staging` | `ANTHROPIC_API_KEY_STAGING` |
  | `production` | `ANTHROPIC_API_KEY_PRODUCTION` |
  | `floor-watch` | `ANTHROPIC_API_KEY_FLOOR_WATCH` |

- **The key travels in the session request.** `SessionRequest.api_key` carries the lead
  case's environment's key to the agent runtime. The Claude Code adapter puts only that key
  in the child process's `ANTHROPIC_API_KEY`. The runtime holds no key of its own.
- **No key, no session.** An empty key makes the adapter raise `AgentRuntimeError`, so the
  session ends `failed` and the case moves to `awaiting-human`, as before.
- **Compose reads the keys from `agent-keys.env`**, an optional file that git ignores, so
  the Compose file does not list environment slugs. Production sets the same variables from
  the deployment's secrets (Ansible and SOPS).
- **A storm session uses the lead case's key.** Every covered case shares one environment.

## Consequences

- Adding an environment that runs triage means adding one variable to the worker.
- Two slugs that differ only in `-` versus `_` map to the same variable. Pick slugs that do
  not collide.
- Rotating a key means changing the variable and restarting the worker.

## Alternatives considered

- **Store the key in the settings store, encrypted.** Rejected: the core would hold an
  encryption key next to the ciphertext, and a secret in the database is what the operator
  ruled out.
- **A key file mapping slugs to keys, like the pin file.** Rejected for now: environment
  variables already carry every other secret in this deployment, and SOPS and Compose feed
  them without a new file format.
- **Keep one deployment key.** Rejected by the operator on 2026-11-22.
