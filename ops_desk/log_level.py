"""Choose the root log level: one-off management commands log only warnings and errors.

An operator runs setup commands at a terminal, and Procrastinate logs several INFO lines each
time Django starts. Those lines bury the command's own output. The web server, the worker,
and the bot are services, so they keep `DJANGO_LOG_LEVEL`.
"""

from __future__ import annotations

import logging
from pathlib import Path

ONE_OFF_FLOOR = "WARNING"


def root_log_level(argv: list[str], configured: str) -> str:
    """Return `configured`, raised to WARNING when `argv` starts a one-off command."""
    if not is_one_off_command(argv):
        return configured
    if logging.getLevelName(configured.upper()) > logging.getLevelName(ONE_OFF_FLOOR):
        return configured
    return ONE_OFF_FLOOR


def is_one_off_command(argv: list[str]) -> bool:
    """True for `manage.py COMMAND` unless the command runs a service (the worker or the bot)."""
    if not argv or Path(argv[0]).name != "manage.py":
        return False
    command = argv[1:3]
    return command[:1] != ["run_bot"] and command != ["procrastinate", "worker"]
