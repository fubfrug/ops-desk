"""Shared pieces of the operator setup commands: arguments, lookups, and the next-step line.

Every setup command finds its environment the same way and ends with a `Next:` line, so an
operator, or an agent following the install guide, always knows what to run next.
`STEP_OPTIONS` is the one place that names each setup command's required options.
"""

from __future__ import annotations

import argparse
import shlex
from argparse import ArgumentParser
from collections.abc import Mapping
from dataclasses import dataclass

from django.core.management.base import CommandError, OutputWrapper

from ops_desk.tenancy.identity import CommandLine
from ops_desk.tenancy.models import Environment, Organization, Role
from ops_desk.tenancy.scoping import readable_environments

MANAGE = "python manage.py"
NO_NEXT_STEP = "--no-next-step"


@dataclass(frozen=True)
class StepOption:
    """One required option of a setup command.

    `placeholder` stands in for the value in a printed `Next:` line, for the reader to fill in.
    """

    flag: str
    placeholder: str
    help: str
    choices: tuple[str, ...] | None = None


ORGANIZATION = StepOption("--organization", "ORG", "Organization slug.")
ENVIRONMENT = StepOption("--environment", "ENV", "Environment slug.")

# Each setup command's required options, in the order a `Next:` line prints them. The
# command's `add_arguments`, every `Next:` line, and `setup` all read this table.
STEP_OPTIONS: dict[str, tuple[StepOption, ...]] = {
    "create_organization": (
        StepOption("--slug", "SLUG", "Short ID, such as acme."),
        StepOption("--name", "NAME", "Display name, such as Acme."),
    ),
    "create_environment": (
        ORGANIZATION,
        StepOption("--slug", "SLUG", "Short ID, such as production."),
        StepOption("--name", "NAME", "Display name, such as Production."),
    ),
    "grant_role": (
        ORGANIZATION,
        ENVIRONMENT,
        StepOption("--username", "USERNAME", "Sign-in name of the user."),
        StepOption("--role", Role.OPERATOR.value, "The role to hold.", tuple(Role.values)),
    ),
    "create_enrollment_token": (ORGANIZATION, ENVIRONMENT),
    "create_alert_source": (
        ORGANIZATION,
        ENVIRONMENT,
        StepOption("--name", "NAME", "A name for the sender."),
    ),
}


def add_option(parser: ArgumentParser, option: StepOption) -> None:
    parser.add_argument(option.flag, required=True, help=option.help, choices=option.choices)


def add_step_arguments(parser: ArgumentParser, command: str) -> None:
    for option in STEP_OPTIONS[command]:
        add_option(parser, option)


def step_arguments(command: str, values: Mapping[str, str] | None = None) -> list[str]:
    """Return `command` and its required options, ready for `call_command`.

    `values` maps a flag, such as `--slug`, to its value. A flag without a value gets its
    placeholder. A flag the command does not take raises `KeyError`.
    """
    values = values or {}
    flags = [option.flag for option in STEP_OPTIONS[command]]
    unknown = set(values) - set(flags)
    if unknown:
        raise KeyError(f"{command} takes no {', '.join(sorted(unknown))}")
    arguments = [command]
    for option in STEP_OPTIONS[command]:
        arguments += [option.flag, values.get(option.flag, option.placeholder)]
    return arguments


def setup_step(command: str, values: Mapping[str, str] | None = None) -> str:
    """Return the command line that runs one setup step, with placeholders the reader fills in."""
    return f"{MANAGE} {shlex.join(step_arguments(command, values))}"


def in_environment(environment: Environment) -> dict[str, str]:
    """The `--organization` and `--environment` values that name `environment`."""
    return {ORGANIZATION.flag: environment.organization.slug, ENVIRONMENT.flag: environment.slug}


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
