"""Record whether the core reached the chat app, for the metrics endpoint (ADR 0016).

The bot loop records each poll and topic delivery records each post. Both run outside the
core process, so the state goes to the `ChatConnection` row, not to an in-memory gauge.
"""

from __future__ import annotations

import logging

from django.db import DatabaseError

from ops_desk import clock
from ops_desk.messaging.models import ChatConnection

logger = logging.getLogger(__name__)


def record_connected(provider: str) -> None:
    now = clock.now()
    save_state(provider, {"connected": True, "checked_at": now, "last_connected_at": now})


def record_disconnected(provider: str) -> None:
    save_state(provider, {"connected": False, "checked_at": clock.now()})


def save_state(provider: str, fields: dict[str, object]) -> None:
    """Upsert the provider's row.

    The state is only a health signal, so a database error is logged and swallowed: it must
    not stop the bot loop or turn a delivered post into a failed job.
    """
    try:
        ChatConnection.objects.update_or_create(provider=provider, defaults=fields)
    except DatabaseError as error:
        logger.error(f"Could not record {provider} connection state: {error}")
