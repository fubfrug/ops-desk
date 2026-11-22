"""What the bot does with one message from a person.

- `/link <code>` anywhere links the sender's account (see `linking`).
- Text in a case topic from a linked account becomes a comment by that user, with the same
  role check as the web UI.
- Text in a case topic from an unlinked account adds nothing. The bot replies with how to
  link, so a stranger in the group cannot write to a case.
- Anything else, such as the General topic, is ignored in slice 1.
"""

from __future__ import annotations

import logging

from ops_desk.cases.operator_actions import CaseActionForbiddenError, EmptyCommentError, comment_as
from ops_desk.messaging.linking import HOW_TO_LINK, LINK_COMMAND, redeem
from ops_desk.messaging.models import CaseTopic, ChatAccountLink
from ops_desk.messaging.seam import IncomingMessage, Messenger
from ops_desk.messaging.signals import written_from_chat
from ops_desk.tenancy.identity import UserIdentity

logger = logging.getLogger(__name__)

INVALID_CODE = "That link code is not valid. Codes work once and expire. Get a new one in ops-desk."


def handle(messenger: Messenger, message: IncomingMessage) -> None:
    command, _, argument = message.text.strip().partition(" ")
    if command.split("@")[0] == LINK_COMMAND:
        link_account(messenger, message, argument)
        return
    topic = (
        CaseTopic.objects.filter(provider=messenger.provider, conversation=message.conversation)
        .select_related("case__environment")
        .first()
    )
    if topic is None:
        return
    link = (
        ChatAccountLink.objects.filter(
            provider=messenger.provider, external_id=message.external_user_id
        )
        .select_related("user")
        .first()
    )
    if link is None:
        logger.info(f"Ignored a message from unlinked account {message.external_user_id}")
        messenger.post(message.conversation, HOW_TO_LINK)
        return
    comment_from_chat(messenger, topic, UserIdentity(link.user), message)


def link_account(messenger: Messenger, message: IncomingMessage, code: str) -> None:
    user = redeem(code, messenger.provider, message.external_user_id) if code else None
    if user is None:
        messenger.post(message.conversation, INVALID_CODE)
        return
    logger.info(f"Linked {messenger.provider} account {message.external_user_id} to user {user.pk}")
    reply = f"Linked. Your messages in case topics now count as comments by {user.get_username()}."
    messenger.post(message.conversation, reply)


def comment_from_chat(
    messenger: Messenger, topic: CaseTopic, identity: UserIdentity, message: IncomingMessage
) -> None:
    """Add the message as the user's comment. It is already in the topic, so no echo."""
    try:
        with written_from_chat():
            comment_as(identity, topic.case, message.text)
    except CaseActionForbiddenError:
        environment = topic.case.environment.slug
        messenger.post(message.conversation, f"Your role in {environment} may not comment.")
    except EmptyCommentError:
        return
