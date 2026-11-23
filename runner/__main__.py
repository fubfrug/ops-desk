"""Entry point for `python -m runner`.

- `python -m runner enroll --core-url URL --name NAME` enrolls once. It reads the one-time
  token from `OPS_DESK_ENROLLMENT_TOKEN`, so the token never sits in the process list.
  `--token=TOKEN` still works, for older instructions.
- `python -m runner run` connects to the core and stays connected. It is the default.

The runner home (`--home`, or `OPS_DESK_RUNNER_HOME`) holds the private key and the runner ID.
`run` also reads the local policy file and the held credentials file. Each defaults to a file
in the runner home; `--policy-file` and `--credentials-file` override them.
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
from runner.held_credentials import HeldCredentialsFileError
from runner.policy import PolicyFileError
from runner.session import HandshakeRefusedError
from runner.toolbox import Toolbox, load_toolbox
from runner.websocket_client import run_forever

# Run as `python -m runner`, this module's `__name__` is "__main__", so name the logger.
logger = logging.getLogger("runner")

DEFAULT_HOME = "/var/lib/ops-desk-runner"
POLICY_FILE = "policy.toml"
HELD_CREDENTIALS_FILE = "held_credentials.toml"
LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
TOKEN_VARIABLE = "OPS_DESK_ENROLLMENT_TOKEN"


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
    enroll_command.add_argument("--token", help=f"Deprecated. Set {TOKEN_VARIABLE} instead.")
    enroll_command.add_argument("--name", required=True)
    run_command = commands.add_parser("run", help="connect to the core and stay connected")
    run_command.add_argument("--policy-file", type=Path)
    run_command.add_argument("--credentials-file", type=Path)
    return parser.parse_args(argv)


def configure_logging(level: str, log_file: Path | None) -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if log_file is not None:
        handlers.append(logging.FileHandler(log_file))
    logging.basicConfig(level=level.upper(), format=LOG_FORMAT, handlers=handlers)


def run_enroll(arguments: argparse.Namespace) -> int:
    token = arguments.token or os.environ.get(TOKEN_VARIABLE, "")
    if not token:
        logger.critical(f"No enrollment token. Set {TOKEN_VARIABLE} to the one-time token.")
        return 1
    try:
        enroll(arguments.core_url, token, arguments.home, arguments.name)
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
    toolbox = toolbox_from_arguments(arguments)
    if toolbox is None:
        return 1
    try:
        asyncio.run(run_forever(credentials, toolbox))
    except HandshakeRefusedError as refused:
        logger.critical(f"The core refused this runner: {refused.reason}")
        return 2
    except KeyboardInterrupt:
        logger.info("Runner stopped.")
    return 0


def toolbox_from_arguments(arguments: argparse.Namespace) -> Toolbox | None:
    """Load the policy and held credentials. Log why and return None if either is malformed."""
    policy_file = getattr(arguments, "policy_file", None) or arguments.home / POLICY_FILE
    credentials_file = getattr(arguments, "credentials_file", None)
    try:
        return load_toolbox(policy_file, credentials_file or arguments.home / HELD_CREDENTIALS_FILE)
    except (PolicyFileError, HeldCredentialsFileError) as error:
        logger.critical(f"Cannot start: {error}")
        return None


def main(argv: list[str] | None = None) -> int:
    arguments = parse_arguments(sys.argv[1:] if argv is None else argv)
    configure_logging(arguments.log_level, arguments.log_file)
    if arguments.command == "enroll":
        return run_enroll(arguments)
    return run_connected(arguments)


if __name__ == "__main__":
    sys.exit(main())
