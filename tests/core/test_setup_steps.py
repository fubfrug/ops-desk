"""Each setup step's printed command line is one its own command accepts."""

from __future__ import annotations

import shlex

import pytest
from django.core.management import get_commands, load_command_class

from ops_desk.setup_commands import MANAGE, setup_step

SETUP_COMMANDS = [
    "create_organization",
    "create_environment",
    "grant_role",
    "create_enrollment_token",
    "create_alert_source",
]


@pytest.mark.parametrize("command", SETUP_COMMANDS)
def test_printed_step_parses_with_the_commands_own_arguments(command: str) -> None:
    words = shlex.split(setup_step(command))
    parser = load_command_class(get_commands()[command], command).create_parser(
        "manage.py", command
    )

    assert words[: len(shlex.split(MANAGE)) + 1] == [*shlex.split(MANAGE), command]
    parser.parse_args(words[len(shlex.split(MANAGE)) + 1 :])
