"""Procrastinate's startup lines stay out of every process's log; INFO lines still show."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
MANAGE_PY = str(REPO / "manage.py")

# Starts Django the way any service does, then logs one INFO line of the core's own.
SERVICE_START = (
    "import django, logging; django.setup(); "
    "logging.getLogger('ops_desk.health').info('core started')"
)


def run_python(arguments: list[str]) -> subprocess.CompletedProcess[str]:
    environment = {
        **os.environ,
        "DJANGO_LOG_LEVEL": "INFO",
        "DJANGO_SETTINGS_MODULE": "ops_desk.settings",
    }
    return subprocess.run(
        [sys.executable, *arguments],
        capture_output=True,
        text=True,
        env=environment,
        cwd=REPO,
        check=True,
    )


def test_a_command_prints_no_info_lines_on_standard_error() -> None:
    finished = run_python([MANAGE_PY, "check"])

    assert finished.stdout.strip() == "System check identified no issues (0 silenced)."
    assert finished.stderr == ""


def test_a_service_keeps_its_info_lines_without_procrastinate_startup_lines() -> None:
    finished = run_python(["-c", SERVICE_START])

    assert "[INFO] ops_desk.health: core started" in finished.stderr
    assert "procrastinate" not in finished.stderr
