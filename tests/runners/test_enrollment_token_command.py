"""`create_enrollment_token` prints a one-time token that enrolls a runner, and the next step."""

from __future__ import annotations

import io

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from django.core.management import CommandError, call_command
from django.test import Client

from ops_desk.audit.models import AuditEntry
from ops_desk.tenancy.models import Environment
from runner_protocol.signing import public_key_text


def create_token(environment: str = "staging") -> list[str]:
    output = io.StringIO()
    arguments = ["--organization", "floor-watch", "--environment", environment]
    call_command("create_enrollment_token", *arguments, stdout=output)
    return output.getvalue().splitlines()


def token_from(printed: list[str]) -> str:
    return printed[printed.index("Store this enrollment token now. It is not shown again:") + 1]


def test_printed_token_enrolls_a_runner(client: Client, staging: Environment) -> None:
    token = token_from(create_token())
    body = {
        "token": token,
        "public_key": public_key_text(Ed25519PrivateKey.generate()),
        "name": "ops-1",
    }

    reply = client.post("/api/runners/enroll/", body, content_type="application/json")

    assert reply.status_code == 201


def test_next_step_reads_the_token_without_putting_it_in_the_command(
    staging: Environment,
) -> None:
    printed = create_token()

    assert printed[0].startswith("Created an enrollment token for floor-watch/staging.")
    assert printed[-1] == (
        "Next: in the runner folder on the runner host, with "
        "OPS_DESK_CORE_URL=https://ops.example.com in .env, run "
        "read -rs OPS_DESK_ENROLLMENT_TOKEN && export OPS_DESK_ENROLLMENT_TOKEN"
        " && docker compose run --rm enroll; unset OPS_DESK_ENROLLMENT_TOKEN"
        " and paste the token at the silent prompt"
    )
    assert token_from(printed) not in printed[-1]


def test_token_creation_is_audited_with_the_command_line_as_actor(staging: Environment) -> None:
    create_token()

    entry = AuditEntry.objects.get(action="runner.enrollment_token.create")
    assert (entry.actor_type, entry.actor_id) == ("command_line", "create_enrollment_token")


def test_unknown_environment_is_an_error(staging: Environment) -> None:
    with pytest.raises(CommandError, match="No environment floor-watch/nowhere"):
        create_token("nowhere")
