# ADR 0011: The runner WebSocket lives in the core's ASGI app, without Django Channels

> **Critical invariant:** the core runs as one uvicorn process. A revoke drops the runner's
> connection through an in-process registry, so the HTTP views and the runner WebSocket must
> share that process. Add a cross-process signal before you add a second core process.

Status: accepted, 2026-11-22

## Context

[Slice 1 plan](../plan/slice-1.md#decisions-to-make-at-the-start) decision 2 asks where the
runner WebSocket lives: Django Channels on the core, or a small separate ASGI endpoint.
[ADR 0004](0004-runner-trust-model.md) needs three things from it. The runner connects out.
Calls and results flow both ways at once. A revoke cuts the runner off at once. Postgres is
the only datastore, so there is no Redis for a channel layer.

## Decision

- **One ASGI app, two routes.** `ops_desk/asgi.py` sends the runner WebSocket path
  (`runner_protocol.endpoints.CONNECT_PATH`, `/runner/connect/`) to a small ASGI handler
  and everything else to Django's ASGI handler. Channels is not used.
- **One uvicorn process serves the core.** It replaces gunicorn:
  `uvicorn ops_desk.asgi:application --lifespan off`.
- **The protocol code does not know about ASGI.** `ops_desk.runners.gateway.serve_runner`
  and `runner.session.run_session` run over a three-method `Transport`
  (`send`, `receive`, `close`). ASGI and the `websockets` client are thin adapters. Tests
  use `runner_protocol.transport.memory_transport_pair`.
- **Revoke is in-process.** `ops_desk.runners.connections.open_connections` maps each
  runner ID to its open transport. The revoke service writes the revoke, then drops the
  connection. The gateway checks again for a revoke after it registers a connection, so a
  revoke that lands during the handshake still wins.
- **The protocol models live in `runner_protocol`,** a third top-level package, as
  [ADR 0007](0007-repo-layout-and-runner-language.md) planned. It imports neither end nor
  any web framework. import-linter enforces that. The runner image ships `runner` and
  `runner_protocol`, and installs only the `runner` dependency group (`cryptography`,
  `websockets`).
- **The runner stays in Python.** This ticket confirms ADR 0007. Sharing `runner_protocol`
  worked, and nothing needed another language.
- **The hello is signed.** The core sends a one-time nonce. The runner signs the nonce, its
  runner ID, and its protocol version with its Ed25519 key. The core checks the signature
  before it reveals whether the runner is revoked.

## Consequences

- No new infrastructure and one new library in the core (uvicorn). Django views run under
  ASGI in a thread pool, which is fine at this load.
- The core cannot scale to more than one process until a revoke can reach another process.
  Postgres `LISTEN`/`NOTIFY` is the likely signal, since Postgres is already there.
- Each gateway database call releases its connection afterward, as Django does at the end of
  each HTTP request. Without that, a long-lived WebSocket would hold a connection open.
- Connection state is stored on the runner row (`connected`, `last_seen_at`). A runner that
  has sent nothing for three heartbeat intervals shows as offline even if the core never saw
  the link close, for example after a core restart.

## Alternatives considered

- **Django Channels.** Rejected: it adds a routing layer and a channel layer that we do not
  need for one process. Across processes it would need Redis or a third-party Postgres layer,
  which is the same problem as `LISTEN`/`NOTIFY` with more parts.
- **A separate ASGI service for the WebSocket.** Rejected: a revoke from the HTTP process
  would need a cross-process signal from day one, and it is one more container to run.
