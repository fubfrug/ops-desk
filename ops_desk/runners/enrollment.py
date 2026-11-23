"""One-time enrollment tokens, and enrolling a runner with one.

An operator or approver creates a token in the UI, or an operator on the core host runs
`manage.py create_enrollment_token`. The runner host runs `python -m runner enroll` (see
`ENROLL_COMMAND`), which generates the key pair locally and sends only the public key and the
token. The token works once and expires after `TOKEN_LIFETIME`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from django.contrib.auth.models import AbstractBaseUser
from django.db import transaction

from ops_desk import clock
from ops_desk.audit.log import record
from ops_desk.runners.lifecycle import audit_runner_event
from ops_desk.runners.models import EnrollmentToken, Runner
from ops_desk.stored_tokens import new_token, token_hash
from ops_desk.tenancy.identity import Actor
from ops_desk.tenancy.models import Environment
from runner_protocol.signing import parse_public_key

TOKEN_LIFETIME = timedelta(hours=1)


# The command that enrolls a runner installed from `deploy/runner/`, run in its folder. The
# runner's `.env` holds the core URL and the runner name. `read -s` takes the token at a silent
# prompt, so it never lands in shell history, a file, or a process argument list.
ENROLL_COMMAND = (
    "read -rs OPS_DESK_ENROLLMENT_TOKEN && export OPS_DESK_ENROLLMENT_TOKEN"
    " && docker compose run --rm enroll; unset OPS_DESK_ENROLLMENT_TOKEN"
)


class EnrollmentRefusedError(Exception):
    """The token is unknown, already used, or expired. The message never says which."""


@dataclass(frozen=True)
class IssuedToken:
    """A new token. `token` is shown once and never stored."""

    token: str
    environment: Environment
    expires_at: datetime


def create_enrollment_token(
    actor: Actor, environment: Environment, created_by: AbstractBaseUser | None = None
) -> IssuedToken:
    """Create a token. The caller has already checked that the actor may manage runners.

    `created_by` is the user who asked for the token. A setup command leaves it empty; its
    audit entry names the command (ADR 0023).
    """
    token = new_token()
    now = clock.now()
    with transaction.atomic():
        stored = EnrollmentToken.objects.create(
            environment=environment,
            token_hash=token_hash(token),
            created_by=created_by,
            created_at=now,
            expires_at=now + TOKEN_LIFETIME,
        )
        record(
            actor=actor,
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
    now = clock.now()
    with transaction.atomic():
        stored = usable_token(token, now)
        runner = Runner.objects.create(
            environment=stored.environment, name=name, public_key=public_key, enrolled_at=now
        )
        stored.used_at = now
        stored.runner = runner
        stored.save(update_fields=["used_at", "runner"])
        audit_runner_event(runner, "runner.enroll", {"name": name, "enrollment_token": stored.pk})
    return runner


def usable_token(token: str, now: datetime) -> EnrollmentToken:
    """Lock and return the unused, unexpired token, or raise `EnrollmentRefusedError`."""
    stored = (
        EnrollmentToken.objects.select_for_update()
        .select_related("environment")
        .filter(token_hash=token_hash(token), used_at__isnull=True, expires_at__gt=now)
        .first()
    )
    if stored is None:
        raise EnrollmentRefusedError("enrollment token is invalid, used, or expired")
    return stored
