"""Entry point for `python -m runner`.

- `python -m runner enroll --core-url URL --token TOKEN --name NAME` enrolls once.
- `python -m runner run` connects to the core and stays connected. It is the default.

The runner home (`--home`, or `OPS_DESK_RUNNER_HOME`) holds the private key and the runner ID.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from pathlib import Path

from runner.credentials import load_credentials
from runner.enrollment import EnrollmentFailedError, enroll
from runner.session import HandshakeRefusedError
from runner.websocket_client import run_forever

logger = logging.getLogger("runner")

DEFAULT_HOME = "/var/lib/ops-desk-runner"
LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"


def parse_arguments(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m runner")
    parser.add_argument(
        "--home", type=Path, default=Path(os.environ.get("OPS_DESK_RUNNER_HOME", DEFAULT_HOME))
    )
    parser.add_argument("--log-level", default="INFO")
    parser.add_argument("--log-file", type=Path)
    commands = parser.add_subparsers(dest="command")
    enroll_command = commands.add_parser("enroll", help="enroll with a one-time token")
    enroll_command.add_argument("--core-url", required=True)
    enroll_command.add_argument("--token", required=True)
    enroll_command.add_argument("--name", required=True)
    commands.add_parser("run", help="connect to the core and stay connected")
    return parser.parse_args(argv)


def configure_logging(level: str, log_file: Path | None) -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if log_file is not None:
        handlers.append(logging.FileHandler(log_file))
    logging.basicConfig(level=level.upper(), format=LOG_FORMAT, handlers=handlers)


def run_enroll(arguments: argparse.Namespace) -> int:
    try:
        enroll(arguments.core_url, arguments.token, arguments.home, arguments.name)
    except EnrollmentFailedError as error:
        logger.critical(f"Enrollment failed: {error}")
        return 1
    return 0


def run_connected(arguments: argparse.Namespace) -> int:
    try:
        credentials = load_credentials(arguments.home)
    except FileNotFoundError:
        logger.critical(f"No runner identity in {arguments.home}. Run `enroll` first.")
        return 1
    try:
        asyncio.run(run_forever(credentials))
    except HandshakeRefusedError as refused:
        logger.critical(f"The core refused this runner: {refused.reason}")
        return 2
    except KeyboardInterrupt:
        logger.info("Runner stopped.")
    return 0


def main(argv: list[str] | None = None) -> int:
    arguments = parse_arguments(sys.argv[1:] if argv is None else argv)
    configure_logging(arguments.log_level, arguments.log_file)
    if arguments.command == "enroll":
        return run_enroll(arguments)
    return run_connected(arguments)


if __name__ == "__main__":
    sys.exit(main())
