"""The real stack: the core's ASGI app under uvicorn, and the runner's WebSocket client.

The runner enrolls over HTTP, connects out over a WebSocket, shows online, and stops for good
when the runner is revoked.
"""

from __future__ import annotations

import asyncio
import socket
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
import uvicorn
from django.contrib.auth.models import User
from django.test import Client

from ops_desk.asgi import application
from ops_desk.tenancy.models import Environment
from runner import enrollment
from runner.session import HandshakeRefusedError
from runner.websocket_client import run_forever

WAIT_SECONDS = 10


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture
def core_url(transactional_db: None, settings: object) -> Iterator[str]:
    """Serve the core's ASGI app with uvicorn in a thread, as production does."""
    settings.ALLOWED_HOSTS = ["127.0.0.1", "testserver"]
    port = free_port()
    config = uvicorn.Config(application, host="127.0.0.1", port=port, lifespan="off")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    wait_until(lambda: server.started)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=WAIT_SECONDS)


def wait_until(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + WAIT_SECONDS
    while not condition():
        if time.monotonic() > deadline:
            raise TimeoutError("condition not met in time")
        time.sleep(0.05)


def runner_state(client: Client) -> str:
    return client.get("/api/runners/").json()["runners"][0]["state"]


def test_runner_connects_out_shows_online_and_stops_when_revoked(
    core_url: str, client: Client, staging: Environment, staging_user: User, tmp_path: Path
) -> None:
    client.force_login(staging_user)
    token = client.post(
        "/api/runners/enrollment-tokens/", {"environment": "staging"}, "application/json"
    ).json()["token"]
    credentials = enrollment.enroll(core_url, token, tmp_path, name="ops-1")
    outcome: dict[str, BaseException] = {}

    def run_runner() -> None:
        try:
            asyncio.run(run_forever(credentials))
        except HandshakeRefusedError as refused:
            outcome["refused"] = refused

    runner_thread = threading.Thread(target=run_runner, daemon=True)
    runner_thread.start()
    wait_until(lambda: runner_state(client) == "online")

    client.post(f"/api/runners/{credentials.runner_id}/revoke/")
    runner_thread.join(timeout=WAIT_SECONDS)

    assert not runner_thread.is_alive()
    assert outcome["refused"].reason == "runner is revoked"
    assert runner_state(client) == "revoked"
