"""`list_setup` shows what exists, never a secret, and points at the first missing step."""

from __future__ import annotations

import io

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from django.contrib.auth.models import User
from django.core.management import call_command

from ops_desk.alerts.models import AlertSource
from ops_desk.runners.enrollment import create_enrollment_token, enroll_runner
from ops_desk.runners.models import EnrollmentToken
from ops_desk.tenancy.identity import CommandLine
from ops_desk.tenancy.models import Environment
from runner_protocol.signing import public_key_text


def list_setup() -> str:
    output = io.StringIO()
    call_command("list_setup", stdout=output)
    return output.getvalue()


@pytest.mark.django_db
def test_an_empty_install_points_at_create_organization() -> None:
    printed = list_setup()

    assert "Organizations\n  (none)" in printed
    assert printed.splitlines()[-1].startswith("Next: python manage.py create_organization")


def test_an_install_without_users_points_at_grant_role(production: Environment) -> None:
    printed = list_setup()

    assert printed.splitlines()[-1] == (
        "Next: python manage.py grant_role --organization ORG --environment ENV "
        "--username USERNAME --role operator"
    )


def test_lists_environments_users_runners_and_alert_sources(
    staging_user: User, production: Environment
) -> None:
    staging = staging_user.environment_roles.get().environment
    source, _token = AlertSource.issue(environment=staging, name="staging alertmanager")

    printed = list_setup()

    assert "  floor-watch  Floor Watch" in printed
    assert "  floor-watch/staging  Staging" in printed
    assert "  floor-watch/production  Production" in printed
    assert "  stella  operator in floor-watch/staging" in printed
    assert f"  {source.pk}  staging alertmanager  floor-watch/staging" in printed
    assert printed.splitlines()[-1].startswith("Next: python manage.py create_enrollment_token")


def test_never_prints_a_token_or_a_token_hash(staging_user: User, clock: object) -> None:
    staging = staging_user.environment_roles.get().environment
    _source, alert_token = AlertSource.issue(environment=staging, name="alertmanager")
    issued = create_enrollment_token(CommandLine("test"), staging)
    hashes = [stored.token_hash for stored in EnrollmentToken.objects.all()]
    hashes += [stored.token_hash for stored in AlertSource.objects.all()]

    printed = list_setup()

    for secret in [alert_token, issued.token, *hashes]:
        assert secret not in printed


def test_lists_runners_with_their_state(staging: Environment, clock: object) -> None:
    issued = create_enrollment_token(CommandLine("test"), staging)
    public_key = public_key_text(Ed25519PrivateKey.generate())
    runner = enroll_runner(issued.token, public_key, "ops-1")

    printed = list_setup()

    assert f"  {runner.pk}  ops-1  floor-watch/staging  never connected" in printed
