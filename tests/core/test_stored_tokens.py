"""New tokens carry a fixed prefix, so none starts with `-`. Tokens issued before still work."""

from __future__ import annotations

from datetime import timedelta

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from django.test import Client

from ops_desk import clock
from ops_desk.runners.models import EnrollmentToken
from ops_desk.stored_tokens import new_token, token_hash
from ops_desk.tenancy.models import Environment
from runner_protocol.signing import public_key_text


def test_new_tokens_never_start_with_a_dash() -> None:
    tokens = [new_token() for _ in range(500)]

    assert all(token.startswith("odt_") for token in tokens)


def test_new_tokens_differ() -> None:
    assert new_token() != new_token()


def test_a_token_issued_before_the_prefix_still_enrolls(
    client: Client, staging: Environment
) -> None:
    unprefixed = "-an-old-token-from-before-the-prefix"
    now = clock.now()
    EnrollmentToken.objects.create(
        environment=staging,
        token_hash=token_hash(unprefixed),
        created_at=now,
        expires_at=now + timedelta(hours=1),
    )
    body = {
        "token": unprefixed,
        "public_key": public_key_text(Ed25519PrivateKey.generate()),
        "name": "ops-1",
    }

    reply = client.post("/api/runners/enroll/", body, content_type="application/json")

    assert reply.status_code == 201
