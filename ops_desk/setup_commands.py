"""Shared pieces of the operator setup commands: the environment lookup and the next-step line.

Every setup command finds its environment the same way and ends with a `Next:` line, so an
operator, or an agent following the install guide, always knows what to run next.
"""

from __future__ import annotations

from django.core.management.base import CommandError, OutputWrapper

from ops_desk.tenancy.identity import CommandLine
from ops_desk.tenancy.models import Environment, Organization
from ops_desk.tenancy.scoping import readable_environments

MANAGE = "python manage.py"
NEXT_STEP_PREFIX = "Next: "


def write_next_step(stdout: OutputWrapper, step: str) -> None:
    stdout.write(f"{NEXT_STEP_PREFIX}{step}")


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
