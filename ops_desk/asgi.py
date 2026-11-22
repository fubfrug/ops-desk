"""ASGI entry point for the core: Django for HTTP, and the runner WebSocket (ADR 0011).

Serve it with one uvicorn process: `uvicorn ops_desk.asgi:application --lifespan off`.
A revoke drops the runner's connection through an in-process registry, so the HTTP views and
the runner WebSocket must share one process.
"""

from __future__ import annotations

import os
from typing import Any

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "ops_desk.settings")
django_application = get_asgi_application()

# Imported after Django setup, because it loads models.
from ops_desk.runners.asgi_transport import Receive, Send, runner_websocket  # noqa: E402
from runner_protocol.endpoints import CONNECT_PATH  # noqa: E402


async def application(scope: dict[str, Any], receive: Receive, send: Send) -> None:
    if scope["type"] != "websocket":
        await django_application(scope, receive, send)
        return
    if scope["path"] == CONNECT_PATH:
        await runner_websocket(scope, receive, send)
        return
    await send({"type": "websocket.close", "code": 1008})
