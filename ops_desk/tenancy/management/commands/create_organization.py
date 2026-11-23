"""Create an organization, or report the one that already has the slug."""

from __future__ import annotations

from argparse import ArgumentParser

from django.core.management.base import BaseCommand

from ops_desk.setup_commands import add_next_step_argument, setup_step, write_next_step
from ops_desk.tenancy.identity import CommandLine
from ops_desk.tenancy.provisioning import create_organization

ACTOR = CommandLine("create_organization")


class Command(BaseCommand):
    """`manage.py create_organization --slug SLUG --name NAME`."""

    help = "Create an organization. Reports the existing one if the slug is taken."

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("--slug", required=True, help="Short ID, such as floor-watch.")
        parser.add_argument("--name", required=True, help="Display name, such as 'Floor Watch'.")
        add_next_step_argument(parser)

    def handle(self, *args: object, **options: str) -> None:
        organization, created = create_organization(ACTOR, options["slug"], options["name"])
        label = f"{organization.slug} ({organization.name})"
        if created:
            self.stdout.write(f"Created organization {label}.")
        else:
            self.stdout.write(f"Organization {label} already exists.")
        write_next_step(self.stdout, options, setup_step("create_environment", organization.slug))
