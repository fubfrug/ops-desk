"""`create_enrollment_token` prints a one-time token that enrolls a runner, and the next step."""

from __future__ import annotations

import io
import shlex

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from django.core.management import CommandError, call_command
from django.test import Client

from ops_desk.audit.models import AuditEntry
from ops_desk.tenancy.models import Environment
from runner.__main__ import parse_arguments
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


def test_next_step_is_the_runner_enroll_command(staging: Environment) -> None:
    printed = create_token()

    token = token_from(printed)
    assert printed[0].startswith("Created an enrollment token for floor-watch/staging.")
    assert printed[-1] == (
        f"Next: on the runner host, run python -m runner enroll --core-url "
        f"https://ops.example.com --token={token} --name RUNNER-NAME"
    )


def test_token_creation_is_audited_with_the_command_line_as_actor(staging: Environment) -> None:
    create_token()

    entry = AuditEntry.objects.get(action="runner.enrollment_token.create")
    assert (entry.actor_type, entry.actor_id) == ("command_line", "create_enrollment_token")


def test_unknown_environment_is_an_error(staging: Environment) -> None:
    with pytest.raises(CommandError, match="No environment floor-watch/nowhere"):
        create_token("nowhere")


def test_next_step_parses_even_when_the_token_starts_with_a_dash(
    monkeypatch: pytest.MonkeyPatch, staging: Environment
) -> None:
    monkeypatch.setattr("ops_desk.runners.enrollment.new_token", lambda: "-starts-with-a-dash")
    printed = create_token()

    command = printed[-1].removeprefix("Next: on the runner host, run python -m runner ")
    arguments = parse_arguments(shlex.split(command))

    assert arguments.token == "-starts-with-a-dash"
