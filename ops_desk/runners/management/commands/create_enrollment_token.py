"""Create a one-time runner enrollment token for an environment and print it once."""

from __future__ import annotations

from argparse import ArgumentParser

from django.conf import settings
from django.core.management.base import BaseCommand

from ops_desk.runners.enrollment import ENROLL_COMMAND, create_enrollment_token
from ops_desk.setup_commands import (
    add_next_step_argument,
    add_step_arguments,
    find_environment,
    write_next_step,
)
from ops_desk.tenancy.identity import CommandLine

ACTOR = CommandLine("create_enrollment_token")


class Command(BaseCommand):
    """`manage.py create_enrollment_token --organization ORG --environment ENV`."""

    help = "Create a runner enrollment token. The token works once and is shown only once."

    def add_arguments(self, parser: ArgumentParser) -> None:
        add_step_arguments(parser, "create_enrollment_token")
        add_next_step_argument(parser)

    def handle(self, *args: object, **options: object) -> None:
        environment = find_environment(
            ACTOR, str(options["organization"]), str(options["environment"])
        )
        issued = create_enrollment_token(ACTOR, environment)
        expires = f"{issued.expires_at:%Y-%m-%d %H:%M %Z}"
        self.stdout.write(
            f"Created an enrollment token for {environment}. It works once, until {expires}."
        )
        self.stdout.write("Store this enrollment token now. It is not shown again:")
        self.stdout.write(issued.token)
        write_next_step(
            self.stdout,
            options,
            f"in the runner folder on the runner host, with OPS_DESK_CORE_URL={settings.CORE_URL} "
            f"in .env, run {ENROLL_COMMAND} and paste the token at the silent prompt",
        )
