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

- **One environment variable per environment:
  `ANTHROPIC_API_KEY_<ORGANIZATION>__<ENVIRONMENT>`** (amended 2026-11-22, see below). Each
  of the organization slug and the environment slug is upper-cased, and every character that
  is not a letter or a digit becomes `_`. A double underscore joins the two.
  `ops_desk.agents.api_keys.api_key_for(environment)` reads it when a session starts, so a
  key change needs a worker restart and nothing else.

  | Organization | Environment | Variable |
  |---|---|---|
  | `floor-watch` | `staging` | `ANTHROPIC_API_KEY_FLOOR_WATCH__STAGING` |
  | `floor-watch` | `production` | `ANTHROPIC_API_KEY_FLOOR_WATCH__PRODUCTION` |
  | `acme` | `production` | `ANTHROPIC_API_KEY_ACME__PRODUCTION` |

- **A shared variable belongs to no one.** If another environment in the deployment maps to
  the same variable, `api_key_for` raises `AmbiguousApiKeyError`. The triage records a
  `failed` session whose problem names the variable and the other environment, never the
  key, and the case moves to `awaiting-human`. Neither environment runs on the shared key.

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
- Two slugs that differ only in `-` versus `_`, or in letter case, map to the same
  variable. Both environments' triages then fail until someone renames one slug.
- The same environment slug in two organizations maps to two variables.
- Rotating a key means changing the variable and restarting the worker.

## Alternatives considered

- **Store the key in the settings store, encrypted.** Rejected: the core would hold an
  encryption key next to the ciphertext, and a secret in the database is what the operator
  ruled out.
- **A key file mapping slugs to keys, like the pin file.** Rejected for now: environment
  variables already carry every other secret in this deployment, and SOPS and Compose feed
  them without a new file format.
- **Keep one deployment key.** Rejected by the operator on 2026-11-22.
- **An injective encoding of the slugs**, such as escaping `-`, `_`, and upper case.
  Rejected: the names get hard to read and to type, and a clash check is simpler to trust.

## Amendments

### 2026-11-22: the organization joins the name, and a clash refuses the key

The first version used `ANTHROPIC_API_KEY_<SLUG>`. A follow-up review found that distinct
slugs can share a variable: `floor-watch`, `floor_watch`, and `Floor-Watch` all mapped to
`ANTHROPIC_API_KEY_FLOOR_WATCH`, and the same slug in two organizations mapped to one name.
An unconfigured environment then ran on another environment's key, which breaks this ADR's
invariant.

- The organization slug joins the name, so the same slug in two organizations gets two keys.
- `api_key_for` compares the variable with every environment in the deployment and refuses a
  shared one. This check, not the naming scheme, is what keeps each key to one environment.
- Existing deployments rename `ANTHROPIC_API_KEY_<SLUG>` to
  `ANTHROPIC_API_KEY_<ORGANIZATION>__<ENVIRONMENT>` in `agent-keys.env`.
