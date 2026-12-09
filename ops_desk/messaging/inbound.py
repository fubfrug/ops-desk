"""What the bot does with one message from a person.

- `/link <code>` anywhere links the sender's account (see `linking`).
- Text in an alert topic from a linked account becomes a comment by that user, with the same
  role check as the web UI.
- Text in an alert topic from an unlinked account adds nothing. The bot replies with how to
  link, so a stranger in the group cannot write to an alert.
- Anything else, such as the General topic, is ignored in slice 1.

The sender's identity is resolved first, and the topic is read through the scoping layer as
that user. A topic whose alert the user may not read is treated like no topic at all, so the
bot confirms nothing about an environment the user has no role in (issue #1).
"""

from __future__ import annotations

import logging

from ops_desk.alerts.operator_actions import (
    AlertActionForbiddenError,
    EmptyCommentError,
    comment_as,
)
from ops_desk.messaging.linking import HOW_TO_LINK, LINK_COMMAND, redeem
from ops_desk.messaging.models import AlertTopic, ChatAccountLink
from ops_desk.messaging.seam import IncomingMessage, Messenger
from ops_desk.messaging.signals import written_from_chat
from ops_desk.tenancy.identity import Identity, SystemTimer, UserIdentity
from ops_desk.tenancy.scoping import scoped

logger = logging.getLogger(__name__)

INVALID_CODE = "That link code is not valid. Codes work once and expire. Get a new one in ops-desk."

# An unlinked sender has no identity. The bot checks only that the conversation is one of its
# own alert topics, which everyone in the group can see, before it explains how to link.
CHAT_BOT = SystemTimer(job="chat_bot")


def handle(messenger: Messenger, message: IncomingMessage) -> None:
    command, _, argument = message.text.strip().partition(" ")
    if command.split("@")[0] == LINK_COMMAND:
        link_account(messenger, message, argument)
        return
    link = (
        ChatAccountLink.objects.filter(
            provider=messenger.provider, external_id=message.external_user_id
        )
        .select_related("user")
        .first()
    )
    if link is None:
        reply_how_to_link(messenger, message)
        return
    identity = UserIdentity(link.user)
    topic = topic_in_scope(identity, messenger, message.conversation)
    if topic is None:
        return
    comment_from_chat(messenger, topic, identity, message)


def topic_in_scope(
    identity: Identity, messenger: Messenger, conversation: str
) -> AlertTopic | None:
    """The alert topic for `conversation`, or None if there is none `identity` may read."""
    return scoped(
        AlertTopic.objects.filter(
            provider=messenger.provider, conversation=conversation
        ).select_related("alert__environment"),
        identity,
    ).first()


def reply_how_to_link(messenger: Messenger, message: IncomingMessage) -> None:
    if topic_in_scope(CHAT_BOT, messenger, message.conversation) is None:
        return
    logger.info(f"Ignored a message from unlinked account {message.external_user_id}")
    messenger.post(message.conversation, HOW_TO_LINK)


def link_account(messenger: Messenger, message: IncomingMessage, code: str) -> None:
    user = redeem(code, messenger.provider, message.external_user_id) if code else None
    if user is None:
        messenger.post(message.conversation, INVALID_CODE)
        return
    logger.info(f"Linked {messenger.provider} account {message.external_user_id} to user {user.pk}")
    reply = f"Linked. Your messages in alert topics now count as comments by {user.get_username()}."
    messenger.post(message.conversation, reply)


def comment_from_chat(
    messenger: Messenger, topic: AlertTopic, identity: UserIdentity, message: IncomingMessage
) -> None:
    """Add the message as the user's comment. It is already in the topic, so no echo."""
    try:
        with written_from_chat():
            comment_as(identity, topic.alert, message.text)
    except AlertActionForbiddenError:
        environment = topic.alert.environment.slug
        messenger.post(message.conversation, f"Your role in {environment} may not comment.")
    except EmptyCommentError:
        return
