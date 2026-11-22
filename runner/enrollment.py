"""Enroll this runner with the core using a one-time token from the runner page.

The runner generates its key pair here and sends only the public key. The request goes out
from the runner to the core; the core never connects in.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from pathlib import Path

from runner.credentials import (
    PRIVATE_KEY_FILE,
    RunnerCredentials,
    create_private_key,
    save_identity,
)
from runner_protocol.endpoints import ENROLL_PATH
from runner_protocol.signing import public_key_text

logger = logging.getLogger(__name__)


REQUEST_TIMEOUT_SECONDS = 30


class EnrollmentFailedError(Exception):
    """Enrollment did not finish. The message holds the reason, from the core if it gave one."""


def enroll(core_url: str, token: str, home: Path, name: str) -> RunnerCredentials:
    """Generate a key pair in `home`, enroll with the core, and save the runner identity.

    On failure the new private key is removed, so a retry with a fresh token can start clean.
    """
    core_url = core_url.rstrip("/")
    try:
        private_key = create_private_key(home)
    except FileExistsError as error:
        raise EnrollmentFailedError(
            f"{home} already holds a key; this runner is enrolled"
        ) from error
    try:
        reply = post_enrollment(core_url, token, public_key_text(private_key), name)
    except EnrollmentFailedError:
        (home / PRIVATE_KEY_FILE).unlink()
        raise
    save_identity(home, reply["runner_id"], core_url)
    logger.info(f"Enrolled as runner {reply['runner_id']} in {reply['environment']}")
    return RunnerCredentials(reply["runner_id"], core_url, private_key)


def post_enrollment(core_url: str, token: str, public_key: str, name: str) -> dict[str, str]:
    body = json.dumps({"token": token, "public_key": public_key, "name": name}).encode()
    request = urllib.request.Request(
        core_url + ENROLL_PATH,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        raise EnrollmentFailedError(f"core refused enrollment: {core_reason(error)}") from error
    except urllib.error.URLError as error:
        raise EnrollmentFailedError(f"cannot reach the core at {core_url}: {error}") from error


def core_reason(error: urllib.error.HTTPError) -> str:
    try:
        return json.loads(error.read())["error"]
    except json.JSONDecodeError, KeyError, TypeError:
        return f"HTTP {error.code}"
