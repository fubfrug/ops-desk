"""Walk a first install through the four setup commands, in order.

It runs `create_organization`, `create_environment`, `grant_role`, and
`create_enrollment_token`. Each step is idempotent except the token, so a rerun reuses what
exists and prints a fresh token. Only the last step prints its `Next:` line, because each
earlier one names the step that `setup` runs anyway.
"""

from __future__ import annotations

from argparse import ArgumentParser
from collections.abc import Mapping

from django.core.management import call_command
from django.core.management.base import BaseCommand

from ops_desk.setup_commands import (
    ENVIRONMENT,
    NO_NEXT_STEP,
    ORGANIZATION,
    add_new_user_arguments,
    add_option,
    step_arguments,
)
from ops_desk.tenancy.models import Role


def setup_steps(options: Mapping[str, object]) -> list[list[str]]:
    """The four commands to run, each as `call_command` arguments."""
    organization = str(options["organization"])
    environment = str(options["environment"])
    in_environment = {ORGANIZATION.flag: organization, ENVIRONMENT.flag: environment}
    user = {"--username": str(options["username"]), "--role": str(options["role"])}
    grant = [
        *step_arguments("grant_role", {**in_environment, **user}),
        "--email",
        str(options["email"]),
    ]
    if options["password_stdin"]:
        grant.append("--password-stdin")
    new_organization = {"--slug": organization, "--name": str(options["organization_name"])}
    new_environment = {
        ORGANIZATION.flag: organization,
        "--slug": environment,
        "--name": str(options["environment_name"]),
    }
    return [
        [*step_arguments("create_organization", new_organization), NO_NEXT_STEP],
        [*step_arguments("create_environment", new_environment), NO_NEXT_STEP],
        [*grant, NO_NEXT_STEP],
        step_arguments("create_enrollment_token", in_environment),
    ]


class Command(BaseCommand):
    """`manage.py setup --organization ORG ... --username NAME [--password-stdin]`."""

    help = "Create an organization, an environment, a user with a role, and a runner token."

    def add_arguments(self, parser: ArgumentParser) -> None:
        add_option(parser, ORGANIZATION)
        add_option(parser, ENVIRONMENT)
        parser.add_argument("--organization-name", required=True)
        parser.add_argument("--environment-name", required=True)
        parser.add_argument("--username", required=True, help="Sign-in name of the first user.")
        parser.add_argument("--role", default=Role.OPERATOR, choices=Role.values)
        add_new_user_arguments(parser)

    def handle(self, *args: object, **options: object) -> None:
        for step in setup_steps(options):
            call_command(*step, stdout=self.stdout)
