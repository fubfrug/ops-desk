"""Create a one-time runner enrollment token for an environment and print it once."""

from __future__ import annotations

from argparse import ArgumentParser

from django.conf import settings
from django.core.management.base import BaseCommand

from ops_desk.runners.enrollment import create_enrollment_token
from ops_desk.setup_commands import find_environment, write_next_step
from ops_desk.tenancy.identity import CommandLine


class Command(BaseCommand):
    """`manage.py create_enrollment_token --organization ORG --environment ENV`."""

    help = "Create a runner enrollment token. The token works once and is shown only once."

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("--organization", required=True, help="Organization slug.")
        parser.add_argument("--environment", required=True, help="Environment slug.")

    def handle(self, *args: object, **options: str) -> None:
        actor = CommandLine("create_enrollment_token")
        environment = find_environment(actor, options["organization"], options["environment"])
        issued = create_enrollment_token(actor, environment)
        expires = f"{issued.expires_at:%Y-%m-%d %H:%M %Z}"
        self.stdout.write(
            f"Created an enrollment token for {environment}. It works once, until {expires}."
        )
        self.stdout.write("Store this enrollment token now. It is not shown again:")
        self.stdout.write(issued.token)
        write_next_step(
            self.stdout,
            f"on the runner host, run python -m runner enroll --core-url {settings.CORE_URL} "
            f"--token={issued.token} --name RUNNER-NAME",
        )
