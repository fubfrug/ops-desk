"""One-off management commands print only their own output; services keep their log level."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from ops_desk.log_level import root_log_level

MANAGE_PY = str(Path(__file__).resolve().parents[2] / "manage.py")


@pytest.mark.parametrize(
    "command",
    [
        ["create_organization", "--slug", "acme", "--name", "Acme"],
        ["list_setup"],
        ["migrate", "--noinput"],
        ["procrastinate", "healthchecks"],
    ],
)
def test_a_one_off_command_logs_only_warnings_and_errors(command: list[str]) -> None:
    assert root_log_level([MANAGE_PY, *command], "INFO") == "WARNING"


@pytest.mark.parametrize(
    "argv",
    [
        [MANAGE_PY, "procrastinate", "worker"],
        [MANAGE_PY, "run_bot"],
        ["/opt/venv/bin/uvicorn", "ops_desk.asgi:application"],
    ],
)
def test_the_server_worker_and_bot_keep_the_configured_level(argv: list[str]) -> None:
    assert root_log_level(argv, "DEBUG") == "DEBUG"


def test_a_one_off_command_keeps_a_configured_level_above_warning() -> None:
    assert root_log_level([MANAGE_PY, "list_setup"], "ERROR") == "ERROR"


def test_a_command_prints_no_info_lines_on_standard_error() -> None:
    environment = {**os.environ, "DJANGO_LOG_LEVEL": "INFO"}

    finished = subprocess.run(
        [sys.executable, MANAGE_PY, "check"],
        capture_output=True,
        text=True,
        env=environment,
        check=True,
    )

    assert finished.stdout.strip() == "System check identified no issues (0 silenced)."
    assert finished.stderr == ""
