"""The bot loop: long-poll the messenger for operator messages and handle each one.

`manage.py run_bot` runs `run_forever` in its own process. The core needs no inbound
webhook, because the loop asks the chat app for messages.
"""

from __future__ import annotations

import logging
import time

from django.db import close_old_connections

from ops_desk.messaging.connection_state import record_connected, record_disconnected
from ops_desk.messaging.inbound import handle
from ops_desk.messaging.seam import Messenger, MessengerUnavailableError

logger = logging.getLogger(__name__)

# Wait after a failed poll, doubling up to the maximum while the chat app stays unreachable.
FIRST_RETRY_SECONDS = 1.0
MAX_RETRY_SECONDS = 60.0


def poll_once(messenger: Messenger) -> int:
    """Receive one batch of messages and handle each. Return how many arrived.

    Raises:
        MessengerUnavailableError: the chat app could not be reached.
    """
    try:
        messages = messenger.receive()
    except MessengerUnavailableError:
        record_disconnected(messenger.provider)
        raise
    record_connected(messenger.provider)
    for message in messages:
        # One message must not stop the bot for everyone, so any error is logged with its
        # traceback and the loop moves on to the next message.
        try:
            handle(messenger, message)
        except Exception:
            logger.exception(f"Failed to handle a message in {message.conversation}")
    return len(messages)


def run_forever(messenger: Messenger) -> None:
    """Poll until the process stops. Back off while the chat app is unreachable."""
    retry_seconds = FIRST_RETRY_SECONDS
    while True:
        close_old_connections()
        try:
            poll_once(messenger)
        except MessengerUnavailableError as error:
            logger.warning(f"Messenger unreachable, retrying in {retry_seconds:.0f}s: {error}")
            time.sleep(retry_seconds)
            retry_seconds = min(retry_seconds * 2, MAX_RETRY_SECONDS)
            continue
        retry_seconds = FIRST_RETRY_SECONDS
