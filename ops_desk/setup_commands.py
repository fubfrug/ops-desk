"""Shared pieces of the operator setup commands: arguments, lookups, and the next-step line.

Every setup command finds its environment the same way and ends with a `Next:` line, so an
operator, or an agent following the install guide, always knows what to run next.
`setup_step` is the one place that spells out each step's command line.
"""

from __future__ import annotations

import argparse
from argparse import ArgumentParser
from collections.abc import Mapping

from django.core.management.base import CommandError, OutputWrapper

from ops_desk.tenancy.identity import CommandLine
from ops_desk.tenancy.models import Environment, Organization
from ops_desk.tenancy.scoping import readable_environments

MANAGE = "python manage.py"
NO_NEXT_STEP = "--no-next-step"


def setup_step(command: str, organization: str = "ORG", environment: str = "ENV") -> str:
    """Return the command line that runs one setup step, with placeholders the reader fills in."""
    in_environment = f"--organization {organization} --environment {environment}"
    arguments = {
        "create_organization": "--slug SLUG --name NAME",
        "create_environment": f"--organization {organization} --slug SLUG --name NAME",
        "grant_role": f"{in_environment} --username USERNAME --role operator",
        "create_enrollment_token": in_environment,
        "create_alert_source": f"{in_environment} --name NAME",
    }
    return f"{MANAGE} {command} {arguments[command]}"


def add_environment_arguments(parser: ArgumentParser) -> None:
    parser.add_argument("--organization", required=True, help="Organization slug.")
    parser.add_argument("--environment", required=True, help="Environment slug.")


def add_new_user_arguments(parser: ArgumentParser) -> None:
    parser.add_argument("--email", default="", help="Email of a new user. Optional.")
    parser.add_argument(
        "--password-stdin",
        action="store_true",
        help="Read a new user's password from the first line of stdin instead of a prompt.",
    )


def add_next_step_argument(parser: ArgumentParser) -> None:
    """Add the hidden flag that `setup` passes to every step but the last."""
    parser.add_argument(NO_NEXT_STEP, action="store_true", help=argparse.SUPPRESS)


def write_next_step(stdout: OutputWrapper, options: Mapping[str, object], step: str) -> None:
    if options.get("no_next_step"):
        return
    stdout.write(f"Next: {step}")


def find_organization(slug: str) -> Organization:
    try:
        return Organization.objects.get(slug=slug)
    except Organization.DoesNotExist as error:
        raise CommandError(
            f"No organization {slug}. Run `{MANAGE} create_organization` first."
        ) from error


def find_environment(identity: CommandLine, organization: str, slug: str) -> Environment:
    lookup = readable_environments(identity).select_related("organization")
    try:
        return lookup.get(organization__slug=organization, slug=slug)
    except Environment.DoesNotExist as error:
        raise CommandError(
            f"No environment {organization}/{slug}. Run `{MANAGE} create_environment` first."
        ) from error
