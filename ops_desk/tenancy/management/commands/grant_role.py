"""Give a user one role in an environment, creating the user first if they do not exist.

The password of a new user comes from a terminal prompt, or from the first line of stdin with
`--password-stdin`. It is never a command-line argument, so it never lands in shell history or
in the process list. An existing user keeps their password.
"""

from __future__ import annotations

import getpass
import sys
from argparse import ArgumentParser

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AbstractBaseUser
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from ops_desk.setup_commands import MANAGE, find_environment, write_next_step
from ops_desk.tenancy.identity import CommandLine
from ops_desk.tenancy.models import Environment, Role
from ops_desk.tenancy.provisioning import RoleChange, grant_role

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
        parser.add_argument("--organization", required=True, help="Organization slug.")
        parser.add_argument("--environment", required=True, help="Environment slug.")
        parser.add_argument("--username", required=True, help="Sign-in name of the user.")
        parser.add_argument("--role", required=True, choices=Role.values)
        parser.add_argument("--email", default="", help="Email of a new user. Optional.")
        parser.add_argument(
            "--password-stdin",
            action="store_true",
            help="Read a new user's password from the first line of stdin instead of a prompt.",
        )

    def handle(self, *args: object, **options: str | bool) -> None:
        environment = find_environment(ACTOR, options["organization"], options["environment"])
        with transaction.atomic():
            user = self.existing_or_new_user(options)
            change, previous = grant_role(ACTOR, user, environment, Role(options["role"]))
        self.report_role(user.get_username(), environment, change, previous, options["role"])
        write_next_step(
            self.stdout,
            f"sign in at {settings.CORE_URL}/ as {user.get_username()}, or run "
            f"{MANAGE} create_enrollment_token --organization {environment.organization.slug} "
            f"--environment {environment.slug}",
        )

    def existing_or_new_user(self, options: dict[str, str | bool]) -> AbstractBaseUser:
        users = get_user_model().objects
        username = options["username"]
        existing = users.filter(username=username).first()
        if existing is not None:
            self.stdout.write(f"Using existing user {username}.")
            return existing
        password = read_password(bool(options["password_stdin"]))
        try:
            validate_password(password)
        except ValidationError as error:
            raise CommandError(" ".join(error.messages)) from error
        user = users.create_user(username=username, email=options["email"], password=password)
        self.stdout.write(f"Created user {username}.")
        return user

    def report_role(
        self,
        username: str,
        environment: Environment,
        change: RoleChange,
        previous: str | None,
        role: str,
    ) -> None:
        messages = {
            RoleChange.GRANTED: f"Granted {username} the {role} role in {environment}.",
            RoleChange.CHANGED: (
                f"Changed {username}'s role in {environment} from {previous} to {role}."
            ),
            RoleChange.UNCHANGED: f"{username} already holds the {role} role in {environment}.",
        }
        self.stdout.write(messages[change])
