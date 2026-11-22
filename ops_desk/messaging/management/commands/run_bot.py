"""Run the bot loop: long-poll the chat app and turn operator messages into case actions."""

from __future__ import annotations

import logging

from django.core.management.base import BaseCommand, CommandError

from ops_desk.messaging import configured
from ops_desk.messaging.bot import run_forever

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    """`manage.py run_bot`. Runs until stopped. Run exactly one per deployment."""

    help = "Long-poll the chat app for operator messages. Needs TELEGRAM_BOT_TOKEN and _CHAT_ID."

    def handle(self, *args: object, **options: object) -> None:
        messenger = configured.messenger()
        if messenger is None:
            raise CommandError("Messaging is off. Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID.")
        logger.info(f"Bot loop started for {messenger.provider}")
        run_forever(messenger)
