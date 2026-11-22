# ADR 0009: Settings registry, pin file format, and who may change settings

> **Critical invariants:** read and change settings only through
> `ops_desk/settings_store/store.py`. A pinned key cannot be changed through the API or the
> web UI. A bad pin file stops the core from starting.

Status: accepted, 2026-11-22

## Context

Ticket #5 builds per-environment settings and pins (spec, [Settings](../spec.md#settings)).
The spec says a config file loaded at startup pins any setting by key, but leaves the file
format, the failure behavior, and who may change a setting open. Ansible deploys the pin file
in Floor Watch.

## Decision

- **The registry is code.** `ops_desk/settings_store/registry.py` lists every key with its
  type (`int` or `str`), default, description, and an optional minimum for integers. A key not
  in the registry does not exist: the API answers 404, and the pin file refuses it. A ticket
  that needs a new setting adds one entry there.
- **The pin file is TOML, one table per environment slug.** The core reads the path from the
  `OPS_DESK_PIN_FILE` environment variable (Django setting `SETTINGS_PIN_FILE`). Unset means
  no pins.

  ```toml
  [environments.production]
  autoclose_window_days = 7
  triage_model = "sonnet"
  ```

  TOML needs no new dependency (`tomllib`), and Ansible templates it easily.
- **A bad pin file stops startup.** A missing file, invalid TOML, an unknown key, a value of
  the wrong type, or a key outside an `[environments.<slug>]` table raises
  `ImproperlyConfigured` in the app's `ready()`. A typo must not leave a setting silently
  unpinned. A slug that matches no environment pins nothing, because environments live in the
  database and startup cannot always reach it.
- **The value comes from the pin, then the stored value, then the default.** A pin does not
  delete the stored value. Removing the pin brings the stored value back.
- **A write to a pinned key answers 409** with `{"error": "managed by code", "pin_source":
  <path>}`. The refusal happens in the store, so the API, the web UI, and any later caller
  all get it.
- **Only an operator or an approver may change settings.** A viewer reads them and gets 403
  on a write. A user with no role gets 404, through the scoping layer. In slice 1 only users
  change settings; `change_setting` takes a `UserIdentity`.
- **The app is `ops_desk.settings_store`.** The name `ops_desk.settings` is Django's settings
  module.
- **The JSON API keeps CSRF protection.** It authenticates with the Django session, so a PUT
  needs the CSRF token like any form post. A token-authenticated client (CLI, agent) needs its
  own auth path when it arrives.

## Consequences

- Changing a pinned value needs a deploy of the pin file and a restart of the core.
- The pin file is checked against the registry at startup, so removing a key from the
  registry fails startup in any deployment that still pins it. Remove the pin first.
- A stored value that no longer fits a key's type after a registry change is returned as-is.
  No slice 1 change needs a type migration.

## Alternatives considered

- **Settings rows with a `pinned` flag written at startup.** Rejected: startup would write to
  the database, and a pin would need its own audit actor.
- **A flat file that pins a key for every environment.** Rejected for now: Floor Watch pins
  per environment, and one table per slug keeps the file explicit. A shared table can be
  added later without breaking existing files.
- **Ignore unknown keys in the pin file with a warning.** Rejected: an operator would see the
  key as editable while believing it was pinned.
