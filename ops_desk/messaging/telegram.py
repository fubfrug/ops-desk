"""The Telegram adapter for the messaging seam. It long-polls the Bot API, so no webhook.

The bot posts in one private supergroup with forum topics turned on. A conversation is the
chat ID, plus `/` and the topic's thread ID for a forum topic. The bot token is part of every
Bot API URL, so no URL, request, or chained exception from this module ever reaches a log.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from typing import Protocol

from ops_desk.messaging.seam import IncomingMessage, MessengerUnavailableError

logger = logging.getLogger(__name__)

API_ROOT = "https://api.telegram.org"
# How long one `getUpdates` call waits for a message before it returns empty.
LONG_POLL_SECONDS = 50
# Extra time the HTTP call waits beyond the long poll before it gives up.
HTTP_GRACE_SECONDS = 10
# Telegram's limits on a topic name and a message's text.
TOPIC_NAME_LIMIT = 128
MESSAGE_TEXT_LIMIT = 4096


class BotApi(Protocol):
    """Calls one Bot API method and returns its `result`."""

    def call(self, method: str, params: dict[str, object]) -> object: ...


class HttpBotApi:
    """Calls the real Bot API over HTTPS with the bot token."""

    def __init__(self, token: str) -> None:
        self._token = token

    def call(self, method: str, params: dict[str, object]) -> object:
        """Raises `MessengerUnavailableError` without the token if the call fails."""
        request = urllib.request.Request(
            f"{API_ROOT}/bot{self._token}/{method}",
            data=json.dumps(params).encode(),
            headers={"Content-Type": "application/json"},
        )
        timeout = LONG_POLL_SECONDS + HTTP_GRACE_SECONDS
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.load(response)["result"]
        except urllib.error.HTTPError as error:
            reason = f"HTTP {error.code}: {describe(error)}"
        except (urllib.error.URLError, OSError, ValueError, KeyError) as error:
            reason = type(error).__name__
        raise MessengerUnavailableError(f"Telegram {method} failed: {reason}") from None


def describe(error: urllib.error.HTTPError) -> str:
    """The Bot API's own `description` of a refused call, or an empty string."""
    try:
        return str(json.load(error)["description"])
    except ValueError, KeyError, OSError:
        return ""


class TelegramMessenger:
    """Implements the messaging seam on one Telegram supergroup.

    It remembers the last update it returned, so each `receive` call confirms the updates
    before it. A restart may deliver the last batch again.
    """

    provider = "telegram"

    def __init__(self, bot_api: BotApi, chat_id: str) -> None:
        self._bot_api = bot_api
        self._chat_id = chat_id
        self._next_update_id = 0

    def create_topic(self, title: str) -> str:
        params = {"chat_id": self._chat_id, "name": title[:TOPIC_NAME_LIMIT]}
        topic = self._bot_api.call("createForumTopic", params)
        return f"{self._chat_id}/{topic['message_thread_id']}"

    def post(self, conversation: str, text: str, notify: bool = False) -> None:
        chat_id, _, thread_id = conversation.partition("/")
        params: dict[str, object] = {
            "chat_id": chat_id,
            "text": text[:MESSAGE_TEXT_LIMIT],
            "disable_notification": not notify,
        }
        if thread_id:
            params["message_thread_id"] = int(thread_id)
        self._bot_api.call("sendMessage", params)

    def receive(self) -> list[IncomingMessage]:
        params = {
            "offset": self._next_update_id,
            "timeout": LONG_POLL_SECONDS,
            "allowed_updates": ["message"],
        }
        updates = self._bot_api.call("getUpdates", params)
        if updates:
            self._next_update_id = updates[-1]["update_id"] + 1
        messages = [incoming_message(update.get("message")) for update in updates]
        return [message for message in messages if message is not None]


def incoming_message(message: dict[str, object] | None) -> IncomingMessage | None:
    """The text message in one update, or None for anything else (a photo, a join, a bot)."""
    if not message or "text" not in message or "from" not in message:
        return None
    if message["from"].get("is_bot"):
        return None
    conversation = str(message["chat"]["id"])
    if message.get("is_topic_message") and message.get("message_thread_id"):
        conversation = f"{conversation}/{message['message_thread_id']}"
    return IncomingMessage(
        external_user_id=str(message["from"]["id"]),
        conversation=conversation,
        text=str(message["text"]),
    )
