"""The JSON API creates one-time enrollment tokens and enrolls runners with them."""

from __future__ import annotations

import base64
from datetime import timedelta

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from django.contrib.auth.models import User
from django.test import Client
from django.utils import timezone

from ops_desk.audit.models import AuditEntry
from ops_desk.tenancy.models import Environment, EnvironmentRole, Role

TOKENS_URL = "/api/runners/enrollment-tokens/"
ENROLL_URL = "/api/runners/enroll/"


def public_key_text() -> str:
    public_key = Ed25519PrivateKey.generate().public_key()
    raw = public_key.public_bytes(Encoding.Raw, PublicFormat.Raw)
    return base64.b64encode(raw).decode()


def create_token(client: Client, user: User, environment_slug: str) -> str:
    client.force_login(user)
    response = client.post(
        TOKENS_URL, {"environment": environment_slug}, content_type="application/json"
    )
    assert response.status_code == 201, response.content
    client.logout()
    return response.json()["token"]


def enroll(client: Client, token: str, name: str = "ops-1") -> object:
    body = {"token": token, "public_key": public_key_text(), "name": name}
    return client.post(ENROLL_URL, body, content_type="application/json")


@pytest.mark.django_db
def test_token_creation_without_login_is_refused(client: Client) -> None:
    response = client.post(TOKENS_URL, {"environment": "staging"}, content_type="application/json")

    assert response.status_code == 401


def test_operator_creates_a_token_with_an_expiry(
    client: Client, staging: Environment, staging_user: User
) -> None:
    client.force_login(staging_user)

    response = client.post(TOKENS_URL, {"environment": "staging"}, content_type="application/json")

    assert response.status_code == 201
    body = response.json()
    assert len(body["token"]) >= 32
    assert body["environment"] == "staging"
    assert body["expires_at"]


def test_token_for_another_environment_is_not_found(
    client: Client, production: Environment, staging_user: User
) -> None:
    client.force_login(staging_user)

    response = client.post(
        TOKENS_URL, {"environment": "production"}, content_type="application/json"
    )

    assert response.status_code == 404


def test_viewer_may_not_create_a_token(client: Client, staging: Environment) -> None:
    viewer = User.objects.create_user(username="vera", password="viewer-pass")
    EnvironmentRole.objects.create(user=viewer, environment=staging, role=Role.VIEWER)
    client.force_login(viewer)

    response = client.post(TOKENS_URL, {"environment": "staging"}, content_type="application/json")

    assert response.status_code == 403


def test_token_creation_is_audited(
    client: Client, staging: Environment, staging_user: User
) -> None:
    create_token(client, staging_user, "staging")
    client.force_login(staging_user)

    entries = client.get("/api/audit/").json()["entries"]

    assert [entry["action"] for entry in entries] == ["runner.enrollment_token.create"]
    assert entries[0]["actor_type"] == "user"
    assert "token" not in entries[0]["payload"]


def test_token_enrolls_a_runner_in_its_environment(
    client: Client, staging: Environment, staging_user: User
) -> None:
    token = create_token(client, staging_user, "staging")

    response = enroll(client, token)

    assert response.status_code == 201
    body = response.json()
    assert body["environment"] == "staging"
    assert body["runner_id"]


def test_token_works_only_once(client: Client, staging: Environment, staging_user: User) -> None:
    token = create_token(client, staging_user, "staging")
    enroll(client, token)

    second = enroll(client, token, name="ops-2")

    assert second.status_code == 403
    assert second.json() == {"error": "enrollment token is invalid, used, or expired"}


def test_expired_token_is_refused(
    client: Client,
    staging: Environment,
    staging_user: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = create_token(client, staging_user, "staging")
    later = timezone.now() + timedelta(hours=2)
    monkeypatch.setattr(timezone, "now", lambda: later)

    response = enroll(client, token)

    assert response.status_code == 403


def test_unknown_token_is_refused(client: Client, staging: Environment) -> None:
    response = enroll(client, "not-a-real-token")

    assert response.status_code == 403


def test_refused_enrollment_is_audited_without_the_token(
    client: Client, staging: Environment
) -> None:
    enroll(client, "not-a-real-token")

    refusal = AuditEntry.objects.get(action="runner.enroll_refused")
    assert refusal.actor_type == "unauthenticated"
    assert refusal.environment is None
    assert "not-a-real-token" not in str(refusal.payload)


def test_malformed_public_key_is_refused(
    client: Client, staging: Environment, staging_user: User
) -> None:
    token = create_token(client, staging_user, "staging")
    body = {"token": token, "public_key": "not base64 key", "name": "ops-1"}

    response = client.post(ENROLL_URL, body, content_type="application/json")

    assert response.status_code == 400


def test_enrollment_is_audited_with_the_runner_as_actor(
    client: Client, staging: Environment, staging_user: User
) -> None:
    token = create_token(client, staging_user, "staging")
    runner_id = enroll(client, token).json()["runner_id"]
    client.force_login(staging_user)

    entries = client.get("/api/audit/").json()["entries"]

    enroll_entry = next(entry for entry in entries if entry["action"] == "runner.enroll")
    assert enroll_entry["actor_type"] == "runner"
    assert enroll_entry["actor_id"] == str(runner_id)
