"""Give a user one role in an environment, creating the user first if they do not exist.

The password of a new user comes from a terminal prompt, or from the first line of stdin with
`--password-stdin`. It is never a command-line argument, so it never lands in shell history or
in the process list. An existing user keeps their password.
"""

from __future__ import annotations

import getpass
import sys
from argparse import ArgumentParser
from collections.abc import Mapping

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AbstractBaseUser
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from ops_desk.setup_commands import (
    add_new_user_arguments,
    add_next_step_argument,
    add_step_arguments,
    find_environment,
    in_environment,
    setup_step,
    write_next_step,
)
from ops_desk.tenancy.identity import CommandLine
from ops_desk.tenancy.models import Environment, Role
from ops_desk.tenancy.provisioning import RoleChange, RoleGrant, create_user, grant_role

ACTOR = CommandLine("grant_role")


def read_password(from_stdin: bool) -> str:
    if from_stdin:
        password = sys.stdin.readline().rstrip("\n")
    else:
        password = getpass.getpass("Password for the new user: ")
        if getpass.getpass("Password again: ") != password:
            raise CommandError("The passwords do not match. No user was created.")
    if not password:
        raise CommandError("The password is empty. No user was created.")
    return password


class Command(BaseCommand):
    """`manage.py grant_role --organization ORG --environment ENV --username NAME --role ROLE`."""

    help = "Give a user a role in an environment. Creates the user if needed."

    def add_arguments(self, parser: ArgumentParser) -> None:
        add_step_arguments(parser, "grant_role")
        add_new_user_arguments(parser)
        add_next_step_argument(parser)

    def handle(self, *args: object, **options: object) -> None:
        environment = find_environment(
            ACTOR, str(options["organization"]), str(options["environment"])
        )
        with transaction.atomic():
            user = self.existing_or_new_user(environment, options)
            granted = grant_role(ACTOR, user, environment, Role(options["role"]))
        self.report_role(user.get_username(), environment, granted)
        enrollment_step = setup_step("create_enrollment_token", in_environment(environment))
        write_next_step(
            self.stdout,
            options,
            f"sign in at {settings.CORE_URL}/ as {user.get_username()}, or run {enrollment_step}",
        )

    def existing_or_new_user(
        self, environment: Environment, options: Mapping[str, object]
    ) -> AbstractBaseUser:
        username = str(options["username"])
        existing = get_user_model().objects.filter(username=username).first()
        if existing is not None:
            self.stdout.write(f"Using existing user {username}.")
            return existing
        password = read_password(bool(options["password_stdin"]))
        try:
            validate_password(password)
        except ValidationError as error:
            raise CommandError(" ".join(error.messages)) from error
        user = create_user(ACTOR, environment, username, str(options["email"]), password)
        self.stdout.write(f"Created user {username}.")
        return user

    def report_role(self, username: str, environment: Environment, granted: RoleGrant) -> None:
        role = granted.role
        messages = {
            RoleChange.GRANTED: f"Granted {username} the {role} role in {environment}.",
            RoleChange.CHANGED: (
                f"Changed {username}'s role in {environment} from {granted.previous} to {role}."
            ),
            RoleChange.UNCHANGED: f"{username} already holds the {role} role in {environment}.",
        }
        self.stdout.write(messages[granted.change])
