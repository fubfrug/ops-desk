"""Which messenger the core uses. Every caller gets it from `messenger`.

Tests replace `messenger` with a fake, so callers must call it through this module.
"""

from __future__ import annotations

from django.conf import settings

from ops_desk.messaging.seam import Messenger
from ops_desk.messaging.telegram import HttpBotApi, TelegramMessenger


def messenger() -> Messenger | None:
    """Return the Telegram messenger, or None when no bot token is set.

    With None, the core posts nothing and the bot loop does not start. Each environment names
    its own group in the `telegram_chat_id` setting.
    """
    if not settings.TELEGRAM_BOT_TOKEN:
        return None
    return TelegramMessenger(HttpBotApi(settings.TELEGRAM_BOT_TOKEN))
