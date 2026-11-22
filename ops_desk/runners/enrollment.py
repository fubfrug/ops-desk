"""One-time enrollment tokens, and enrolling a runner with one.

The environment owner creates a token in the UI. The runner host runs
`python -m runner enroll`, which generates the key pair locally and sends only the public key
and the token. The token works once and expires after `TOKEN_LIFETIME`.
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
from ops_desk.runners.identity import RunnerIdentity
from ops_desk.runners.models import EnrollmentToken, Runner
from ops_desk.tenancy.identity import UserIdentity
from ops_desk.tenancy.models import Environment
from runner_protocol.signing import parse_public_key

TOKEN_LIFETIME = timedelta(hours=1)


class EnrollmentRefusedError(Exception):
    """The token is unknown, already used, or expired. The message never says which."""


@dataclass(frozen=True)
class IssuedToken:
    """A new token. `token` is shown once and never stored."""

    token: str
    environment: Environment
    expires_at: datetime


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_enrollment_token(user: AbstractBaseUser, environment: Environment) -> IssuedToken:
    """Create a token. The caller has already checked that the user may manage runners."""
    token = secrets.token_urlsafe(32)
    now = timezone.now()
    with transaction.atomic():
        stored = EnrollmentToken.objects.create(
            environment=environment,
            token_hash=hash_token(token),
            created_by=user,
            created_at=now,
            expires_at=now + TOKEN_LIFETIME,
        )
        record(
            actor=UserIdentity(user),
            environment=environment,
            action="runner.enrollment_token.create",
            target_type="enrollment_token",
            target_id=str(stored.pk),
            payload={"expires_at": stored.expires_at.isoformat()},
        )
    return IssuedToken(token=token, environment=environment, expires_at=stored.expires_at)


def enroll_runner(token: str, public_key: str, name: str) -> Runner:
    """Use up `token` and enroll a runner with `public_key` in the token's environment.

    Raises:
        InvalidPublicKeyError: `public_key` is not a base64 Ed25519 key.
        EnrollmentRefusedError: the token is unknown, used, or expired.
    """
    parse_public_key(public_key)
    now = timezone.now()
    with transaction.atomic():
        stored = usable_token(token, now)
        runner = Runner.objects.create(
            environment=stored.environment, name=name, public_key=public_key, enrolled_at=now
        )
        stored.used_at = now
        stored.runner = runner
        stored.save(update_fields=["used_at", "runner"])
        record(
            actor=RunnerIdentity(runner),
            environment=runner.environment,
            action="runner.enroll",
            target_type="runner",
            target_id=str(runner.pk),
            payload={"name": name, "enrollment_token": stored.pk},
        )
    return runner


def usable_token(token: str, now: datetime) -> EnrollmentToken:
    """Lock and return the unused, unexpired token, or raise `EnrollmentRefusedError`."""
    stored = (
        EnrollmentToken.objects.select_for_update()
        .select_related("environment")
        .filter(token_hash=hash_token(token), used_at__isnull=True, expires_at__gt=now)
        .first()
    )
    if stored is None:
        raise EnrollmentRefusedError("enrollment token is invalid, used, or expired")
    return stored
