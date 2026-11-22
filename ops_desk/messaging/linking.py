"""Chat account linking: issue a one-time code, and redeem it from the chat app.

A user asks the web UI or API for a code, then sends `/link <code>` to the bot. The account
that sent it then speaks for that user. Each link is audited in every environment where the
user holds a role, because it lets that account comment there.
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.contrib.auth.models import AbstractBaseUser
from django.db import transaction
from django.utils import timezone

from ops_desk.audit.log import record
from ops_desk.messaging.models import ChatAccountLink, LinkCode
from ops_desk.tenancy.identity import UserIdentity

CODE_LIFETIME = timedelta(minutes=15)
CODE_LENGTH = 10
# Letters and digits a person can type on a phone without mixing up 0/O or 1/I/L.
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
LINK_COMMAND = "/link"
# The bot's reply to an account that is not linked yet.
HOW_TO_LINK = (
    "This chat account is not linked to an ops-desk user, so your message was not added to "
    f"the case. Open Chat links in ops-desk, get a code, and send {LINK_COMMAND} <code> to me."
)


@dataclass(frozen=True)
class IssuedCode:
    code: str
    expires_at: datetime


def issue_code(user: AbstractBaseUser) -> IssuedCode:
    """Create a code for `user`. Only its hash is stored, so the code is shown once."""
    code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
    expires_at = timezone.now() + CODE_LIFETIME
    LinkCode.objects.create(user=user, code_hash=hash_code(code), expires_at=expires_at)
    return IssuedCode(code=code, expires_at=expires_at)


def link_instructions(code: str) -> str:
    minutes = int(CODE_LIFETIME.total_seconds() // 60)
    return f"Send {LINK_COMMAND} {code} to the bot within {minutes} minutes."


def redeem(code: str, provider: str, external_id: str) -> AbstractBaseUser | None:
    """Link the chat account to the code's user and use up the code.

    Returns the user, or None if the code is unknown, used, or expired. An account that
    was linked to someone else before now speaks for the code's user instead.
    """
    now = timezone.now()
    with transaction.atomic():
        link_code = (
            LinkCode.objects.select_for_update()
            .filter(code_hash=hash_code(code), used_at__isnull=True, expires_at__gt=now)
            .select_related("user")
            .first()
        )
        if link_code is None:
            return None
        link_code.used_at = now
        link_code.save(update_fields=["used_at"])
        ChatAccountLink.objects.update_or_create(
            provider=provider, external_id=external_id, defaults={"user": link_code.user}
        )
        audit_link(link_code.user, provider, external_id)
    return link_code.user


def audit_link(user: AbstractBaseUser, provider: str, external_id: str) -> None:
    identity = UserIdentity(user)
    for environment in identity.readable_environments().distinct():
        record(
            actor=identity,
            environment=environment,
            action="chat_account.link",
            target_type="user",
            target_id=str(user.pk),
            payload={"provider": provider, "external_id": external_id},
        )


def hash_code(code: str) -> str:
    """Codes compare case-insensitively, since phones capitalize words on their own."""
    return hashlib.sha256(code.strip().upper().encode()).hexdigest()
