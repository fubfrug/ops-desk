"""The core's paths the runner calls. The runner always opens the connection (ADR 0004)."""

from __future__ import annotations

# HTTP POST with the one-time token and the runner's public key.
ENROLL_PATH = "/api/runners/enroll/"

# The runner WebSocket. ADR 0011 serves it from the core's ASGI app.
CONNECT_PATH = "/runner/connect/"
