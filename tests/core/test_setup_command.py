"""`setup` walks a first install through organization, environment, user, and runner token."""

from __future__ import annotations

import io

import pytest
from django.core.management import call_command
from django.test import Client

SETUP = (
    "setup",
    "--organization",
    "acme",
    "--organization-name",
    "Acme",
    "--environment",
    "production",
    "--environment-name",
    "Production",
    "--username",
    "olive",
    "--password-stdin",
)


def run_setup(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    monkeypatch.setattr("sys.stdin", io.StringIO("long-enough-secret\n"))
    output = io.StringIO()
    call_command(*SETUP, stdout=output)
    return output.getvalue().splitlines()


@pytest.mark.django_db
def test_setup_makes_everything_a_first_install_needs(
    monkeypatch: pytest.MonkeyPatch, client: Client
) -> None:
    printed = run_setup(monkeypatch)

    assert printed[0] == "Created organization acme (Acme)."
    assert "Created environment acme/production (Production)." in printed
    assert "Granted olive the operator role in acme/production." in printed
    assert "Store this enrollment token now. It is not shown again:" in printed
    assert client.login(username="olive", password="long-enough-secret")


@pytest.mark.django_db
def test_setup_prints_only_the_last_next_step(monkeypatch: pytest.MonkeyPatch) -> None:
    printed = run_setup(monkeypatch)

    next_steps = [line for line in printed if line.startswith("Next: ")]
    assert len(next_steps) == 1
    assert next_steps[0].startswith("Next: on the runner host, run python -m runner enroll")


@pytest.mark.django_db
def test_setup_run_twice_reuses_what_exists(monkeypatch: pytest.MonkeyPatch) -> None:
    run_setup(monkeypatch)

    printed = run_setup(monkeypatch)

    assert printed[0] == "Organization acme (Acme) already exists."
    assert "Using existing user olive." in printed
    assert "olive already holds the operator role in acme/production." in printed
