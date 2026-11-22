"""First-run setup commands create organizations and environments, and say what to do next."""

from __future__ import annotations

import io

import pytest
from django.core.management import CommandError, call_command

from ops_desk.audit.models import AuditEntry
from ops_desk.tenancy.models import Environment, Organization


def run(*arguments: str) -> str:
    output = io.StringIO()
    call_command(*arguments, stdout=output)
    return output.getvalue()


@pytest.mark.django_db
def test_create_organization_reports_it_and_the_next_step() -> None:
    printed = run("create_organization", "--slug", "acme", "--name", "Acme")

    assert printed.splitlines()[0] == "Created organization acme (Acme)."
    assert "Next: python manage.py create_environment --organization acme" in printed


@pytest.mark.django_db
def test_create_organization_twice_reports_the_existing_one() -> None:
    run("create_organization", "--slug", "acme", "--name", "Acme")

    printed = run("create_organization", "--slug", "acme", "--name", "Other name")

    assert printed.splitlines()[0] == "Organization acme (Acme) already exists."
    assert "Next: python manage.py create_environment" in printed


def test_create_environment_audits_the_command_line_as_actor(
    organization: Organization,
) -> None:
    printed = run(
        "create_environment",
        "--organization",
        "floor-watch",
        "--slug",
        "lab",
        "--name",
        "Lab",
    )

    assert printed.splitlines()[0] == "Created environment floor-watch/lab (Lab)."
    entry = AuditEntry.objects.get(action="environment.create")
    assert (entry.actor_type, entry.actor_id) == ("command_line", "create_environment")
    assert entry.environment.slug == "lab"


def test_create_environment_names_the_api_key_variable_and_next_step(
    organization: Organization,
) -> None:
    printed = run(
        "create_environment", "--organization", "floor-watch", "--slug", "lab", "--name", "Lab"
    )

    assert "ANTHROPIC_API_KEY_FLOOR_WATCH__LAB" in printed
    assert (
        "Next: python manage.py grant_role --organization floor-watch --environment lab" in printed
    )


def test_create_environment_twice_reports_the_existing_one(staging: Environment) -> None:
    printed = run(
        "create_environment",
        "--organization",
        "floor-watch",
        "--slug",
        "staging",
        "--name",
        "Anything",
    )

    assert printed.splitlines()[0] == "Environment floor-watch/staging (Staging) already exists."
    assert not AuditEntry.objects.filter(action="environment.create").exists()


@pytest.mark.django_db
def test_create_environment_in_an_unknown_organization_is_an_error() -> None:
    with pytest.raises(CommandError, match="No organization nowhere"):
        run("create_environment", "--organization", "nowhere", "--slug", "lab", "--name", "Lab")
