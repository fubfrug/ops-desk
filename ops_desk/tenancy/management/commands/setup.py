"""Walk a first install through the four setup commands, in order.

It runs `create_organization`, `create_environment`, `grant_role`, and
`create_enrollment_token`. Each step is idempotent except the token, so a rerun reuses what
exists and prints a fresh token. Only the last step's `Next:` line is printed, because each
earlier one names the step that `setup` runs anyway.
"""

from __future__ import annotations

import io
from argparse import ArgumentParser

from django.core.management import call_command
from django.core.management.base import BaseCommand

from ops_desk.setup_commands import NEXT_STEP_PREFIX
from ops_desk.tenancy.models import Role


def setup_steps(options: dict[str, str | bool]) -> list[list[str]]:
    """The four commands to run, each as `call_command` arguments."""
    organization = str(options["organization"])
    environment = str(options["environment"])
    place = ["--organization", organization, "--environment", environment]
    user = ["--username", str(options["username"]), "--role", str(options["role"])]
    user += ["--email", str(options["email"])]
    if options["password_stdin"]:
        user.append("--password-stdin")
    return [
        [
            "create_organization",
            "--slug",
            organization,
            "--name",
            str(options["organization_name"]),
        ],
        ["create_environment", "--organization", organization, "--slug", environment]
        + ["--name", str(options["environment_name"])],
        ["grant_role", *place, *user],
        ["create_enrollment_token", *place],
    ]


class Command(BaseCommand):
    """`manage.py setup --organization ORG ... --username NAME [--password-stdin]`."""

    help = "Create an organization, an environment, a user with a role, and a runner token."

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("--organization", required=True, help="Organization slug.")
        parser.add_argument("--organization-name", required=True)
        parser.add_argument("--environment", required=True, help="Environment slug.")
        parser.add_argument("--environment-name", required=True)
        parser.add_argument("--username", required=True, help="Sign-in name of the first user.")
        parser.add_argument("--role", default=Role.OPERATOR, choices=Role.values)
        parser.add_argument("--email", default="", help="Email of a new user. Optional.")
        parser.add_argument(
            "--password-stdin",
            action="store_true",
            help="Read a new user's password from the first line of stdin instead of a prompt.",
        )

    def handle(self, *args: object, **options: str | bool) -> None:
        steps = setup_steps(options)
        for step in steps[:-1]:
            self.run_step(step, keep_next_step=False)
        self.run_step(steps[-1], keep_next_step=True)

    def run_step(self, arguments: list[str], keep_next_step: bool) -> None:
        output = io.StringIO()
        call_command(*arguments, stdout=output)
        for line in output.getvalue().splitlines():
            if keep_next_step or not line.startswith(NEXT_STEP_PREFIX):
                self.stdout.write(line)
