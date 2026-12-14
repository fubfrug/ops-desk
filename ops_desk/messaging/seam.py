"""The messaging seam: how the core talks to the operator's chat app (ADR 0003).

Telegram is the only adapter in slice 1. A conversation is an opaque string the adapter
gives out and reads back: an alert topic, or a direct chat with the bot. The core stores it
and never looks inside it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class MessengerUnavailableError(Exception):
    """The chat app could not be reached, or it refused the request.

    The message never contains a credential, so callers may log it.
    """


@dataclass(frozen=True)
class IncomingMessage:
    """One text message a person sent where the bot can read it.

    `external_user_id` is the sender's account ID in the chat app. `conversation` is where
    the message was sent; a reply posted to the same conversation lands next to it.
    """

    external_user_id: str
    conversation: str
    text: str


class Messenger(Protocol):
    """A chat app the core posts alert timelines to and reads operator messages from."""

    @property
    def provider(self) -> str:
        """The chat app's name, such as `telegram`. Account links store it."""
        ...

    def create_topic(self, title: str, group: str) -> str:
        """Create a topic for one alert in the chat group `group`, and return its conversation.

        `group` is the adapter's ID for the alert's environment's group, from the
        `telegram_chat_id` setting. Each environment has its own group (ADR 0015).
        """
        ...

    def post(self, conversation: str, text: str, notify: bool = False) -> None:
        """Post `text` to the conversation. Only `notify=True` makes the operator's phone ring."""
        ...

    def receive(self) -> list[IncomingMessage]:
        """Wait for new messages and return them. An empty list means none arrived in time."""
        ...
