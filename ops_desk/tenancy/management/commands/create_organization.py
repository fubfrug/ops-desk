"""Create an organization, or report the one that already has the slug."""

from __future__ import annotations

from argparse import ArgumentParser

from django.core.management.base import BaseCommand

from ops_desk.setup_commands import (
    ORGANIZATION,
    add_next_step_argument,
    add_step_arguments,
    setup_step,
    write_next_step,
)
from ops_desk.tenancy.identity import CommandLine
from ops_desk.tenancy.provisioning import create_organization

ACTOR = CommandLine("create_organization")


class Command(BaseCommand):
    """`manage.py create_organization --slug SLUG --name NAME`."""

    help = "Create an organization. Reports the existing one if the slug is taken."

    def add_arguments(self, parser: ArgumentParser) -> None:
        add_step_arguments(parser, "create_organization")
        add_next_step_argument(parser)

    def handle(self, *args: object, **options: object) -> None:
        organization, created = create_organization(
            ACTOR, str(options["slug"]), str(options["name"])
        )
        label = f"{organization.slug} ({organization.name})"
        if created:
            self.stdout.write(f"Created organization {label}.")
        else:
            self.stdout.write(f"Organization {label} already exists.")
        next_step = setup_step("create_environment", {ORGANIZATION.flag: organization.slug})
        write_next_step(self.stdout, options, next_step)
