"""`grant_role` creates or reuses a user and gives them one role, without a password argument."""

from __future__ import annotations

import io

import pytest
from django.contrib.auth.models import User
from django.core.management import CommandError, call_command
from django.test import Client

from ops_desk.audit.models import AuditEntry
from ops_desk.tenancy.models import Environment

GRANT = ("grant_role", "--organization", "floor-watch", "--environment", "staging")


def grant(
    monkeypatch: pytest.MonkeyPatch, username: str, role: str, stdin: str | None = None
) -> str:
    arguments = [*GRANT, "--username", username, "--role", role]
    if stdin is not None:
        monkeypatch.setattr("sys.stdin", io.StringIO(stdin))
        arguments.append("--password-stdin")
    output = io.StringIO()
    call_command(*arguments, stdout=output)
    return output.getvalue()


def test_new_user_reads_the_password_from_stdin_and_can_sign_in(
    monkeypatch: pytest.MonkeyPatch, staging: Environment, client: Client
) -> None:
    printed = grant(monkeypatch, "olive", "operator", stdin="long-enough-secret\n")

    assert printed.splitlines()[0] == "Created user olive."
    assert printed.splitlines()[1] == "Granted olive the operator role in floor-watch/staging."
    assert client.login(username="olive", password="long-enough-secret")
    assert "Next: " in printed


def test_new_user_without_stdin_is_asked_twice_at_the_terminal(
    monkeypatch: pytest.MonkeyPatch, staging: Environment, client: Client
) -> None:
    answers = iter(["typed-secret-1", "typed-secret-1"])
    monkeypatch.setattr("getpass.getpass", lambda prompt: next(answers))

    grant(monkeypatch, "olive", "viewer")

    assert client.login(username="olive", password="typed-secret-1")


def test_mismatched_terminal_passwords_create_no_user(
    monkeypatch: pytest.MonkeyPatch, staging: Environment
) -> None:
    answers = iter(["typed-secret-1", "typed-secret-2"])
    monkeypatch.setattr("getpass.getpass", lambda prompt: next(answers))

    with pytest.raises(CommandError, match="do not match"):
        grant(monkeypatch, "olive", "viewer")

    assert not User.objects.filter(username="olive").exists()


def test_empty_password_is_refused(monkeypatch: pytest.MonkeyPatch, staging: Environment) -> None:
    with pytest.raises(CommandError, match="empty"):
        grant(monkeypatch, "olive", "viewer", stdin="\n")


def test_existing_user_is_reused_and_keeps_their_password(
    monkeypatch: pytest.MonkeyPatch, staging_user: User, production: Environment, client: Client
) -> None:
    arguments = ["grant_role", "--organization", "floor-watch", "--environment", "production"]
    output = io.StringIO()
    call_command(*arguments, "--username", "stella", "--role", "approver", stdout=output)

    assert output.getvalue().splitlines()[0] == "Using existing user stella."
    assert client.login(username="stella", password="staging-pass")


def test_granting_the_same_role_again_changes_nothing(
    monkeypatch: pytest.MonkeyPatch, staging_user: User
) -> None:
    printed = grant(monkeypatch, "stella", "operator")

    assert "stella already holds the operator role in floor-watch/staging." in printed
    assert not AuditEntry.objects.filter(action="environment.role_grant").exists()


def test_a_different_role_replaces_the_old_one_and_is_audited(
    monkeypatch: pytest.MonkeyPatch, staging_user: User
) -> None:
    printed = grant(monkeypatch, "stella", "viewer")

    assert "Changed stella's role in floor-watch/staging from operator to viewer." in printed
    entry = AuditEntry.objects.get(action="environment.role_grant")
    assert (entry.actor_type, entry.actor_id) == ("command_line", "grant_role")
    assert entry.payload == {"username": "stella", "role": "viewer", "previous_role": "operator"}


def test_unknown_role_is_refused(monkeypatch: pytest.MonkeyPatch, staging_user: User) -> None:
    with pytest.raises(CommandError):
        grant(monkeypatch, "stella", "owner")


def test_there_is_no_password_argument() -> None:
    with pytest.raises(CommandError):
        call_command(*GRANT, "--username", "olive", "--role", "viewer", "--password", "secret")


def test_creating_a_user_is_audited_with_the_command_line_as_actor(
    monkeypatch: pytest.MonkeyPatch, staging: Environment
) -> None:
    grant(monkeypatch, "olive", "operator", stdin="long-enough-secret\n")

    entry = AuditEntry.objects.get(action="user.create")
    olive = User.objects.get(username="olive")
    assert (entry.actor_type, entry.actor_id) == ("command_line", "grant_role")
    assert (entry.environment, entry.target_type, entry.target_id) == (
        staging,
        "user",
        str(olive.pk),
    )
    assert entry.payload == {"username": "olive"}


def test_reusing_an_existing_user_writes_no_user_entry(
    monkeypatch: pytest.MonkeyPatch, staging_user: User
) -> None:
    grant(monkeypatch, "stella", "viewer")

    assert not AuditEntry.objects.filter(action="user.create").exists()
