"""Create an environment in an organization, or report the one that already has the slug."""

from __future__ import annotations

from argparse import ArgumentParser

from django.core.management.base import BaseCommand

from ops_desk.agents.api_keys import api_key_variable
from ops_desk.setup_commands import (
    add_next_step_argument,
    add_step_arguments,
    find_organization,
    in_environment,
    setup_step,
    write_next_step,
)
from ops_desk.tenancy.identity import CommandLine
from ops_desk.tenancy.provisioning import create_environment

ACTOR = CommandLine("create_environment")


class Command(BaseCommand):
    """`manage.py create_environment --organization ORG --slug SLUG --name NAME`."""

    help = "Create an environment. Reports the existing one if the slug is taken."

    def add_arguments(self, parser: ArgumentParser) -> None:
        add_step_arguments(parser, "create_environment")
        add_next_step_argument(parser)

    def handle(self, *args: object, **options: object) -> None:
        organization = find_organization(str(options["organization"]))
        environment, created = create_environment(
            ACTOR, organization, str(options["slug"]), str(options["name"])
        )
        label = f"{environment} ({environment.name})"
        if created:
            self.stdout.write(f"Created environment {label}.")
        else:
            self.stdout.write(f"Environment {label} already exists.")
        variable = api_key_variable(environment)
        self.stdout.write(f"Triage reads this environment's Anthropic API key from {variable}.")
        next_step = setup_step("grant_role", in_environment(environment))
        write_next_step(self.stdout, options, next_step)
