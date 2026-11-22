"""The runner protocol boundary: a real runner session and core gateway over an in-memory link.

Each scenario runs inside `async_to_sync`, so the gateway's database calls run on the test
thread and see the test transaction.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from asgiref.sync import async_to_sync
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from runner.credentials import RunnerCredentials
from runner.session import HandshakeRefusedError, handshake
from runner_protocol.messages import Heartbeat, Refusal, Welcome, decode, encode

CORE_CURRENT = 7


@pytest.fixture
def connect(core_link: Callable) -> Callable[[RunnerCredentials, int], Welcome]:
    """Handshake with a core whose current version is `CORE_CURRENT`."""
    return lambda credentials, protocol_version: handshake_once(
        core_link, credentials, protocol_version
    )


def handshake_once(
    core_link: Callable, credentials: RunnerCredentials, protocol_version: int
) -> Welcome:

    async def scenario() -> Welcome:
        async with core_link(current_version=CORE_CURRENT) as link:
            return await handshake(link.runner_end, credentials, protocol_version)

    return async_to_sync(scenario)()


def test_current_version_is_welcomed_without_warning(
    staging_runner: RunnerCredentials, connect: Callable
) -> None:
    welcome = connect(staging_runner, protocol_version=CORE_CURRENT)

    assert welcome.protocol_version == CORE_CURRENT
    assert welcome.warning is None


@pytest.mark.parametrize("versions_behind", [1, 2])
def test_older_supported_version_is_welcomed_with_a_warning(
    staging_runner: RunnerCredentials, versions_behind: int, connect: Callable
) -> None:
    welcome = connect(staging_runner, protocol_version=CORE_CURRENT - versions_behind)

    assert welcome.warning is not None
    assert f"protocol {CORE_CURRENT - versions_behind}" in welcome.warning
    assert "upgrade the runner" in welcome.warning


def test_three_versions_behind_is_refused_with_a_reason(
    staging_runner: RunnerCredentials, connect: Callable
) -> None:
    with pytest.raises(HandshakeRefusedError) as refused:
        connect(staging_runner, protocol_version=CORE_CURRENT - 3)

    assert "protocol 4 is no longer supported" in refused.value.reason
    assert "5 to 7" in refused.value.reason


def test_newer_version_than_the_core_is_refused(
    staging_runner: RunnerCredentials, connect: Callable
) -> None:
    with pytest.raises(HandshakeRefusedError, match="newer than"):
        connect(staging_runner, protocol_version=CORE_CURRENT + 1)


def test_version_refusal_is_audited(
    staging_runner: RunnerCredentials, connect: Callable, client: object, staging_user: object
) -> None:
    with pytest.raises(HandshakeRefusedError):
        connect(staging_runner, protocol_version=CORE_CURRENT - 3)
    client.force_login(staging_user)

    entries = client.get("/api/audit/").json()["entries"]

    refusal = next(entry for entry in entries if entry["action"] == "runner.refuse")
    assert refusal["actor_type"] == "runner"
    assert refusal["payload"]["protocol_version"] == CORE_CURRENT - 3


def test_wrong_key_is_refused(staging_runner: RunnerCredentials, connect: Callable) -> None:
    impostor = RunnerCredentials(
        staging_runner.runner_id, staging_runner.core_url, Ed25519PrivateKey.generate()
    )

    with pytest.raises(HandshakeRefusedError, match="signature"):
        connect(impostor, protocol_version=CORE_CURRENT)


@pytest.mark.django_db
def test_unknown_runner_is_refused(connect: Callable) -> None:
    stranger = RunnerCredentials("99999", "http://core.test", Ed25519PrivateKey.generate())

    with pytest.raises(HandshakeRefusedError, match="unknown runner"):
        connect(stranger, protocol_version=CORE_CURRENT)


def test_connected_runner_shows_online_with_its_versions(
    staging_runner: RunnerCredentials, core_link: Callable, api_get: Callable
) -> None:
    async def scenario() -> dict:
        async with core_link(current_version=CORE_CURRENT) as link:
            await handshake(link.runner_end, staging_runner, CORE_CURRENT - 1)
            return (await api_get("/api/runners/"))["runners"][0]

    shown = async_to_sync(scenario)()

    assert shown["state"] == "online"
    assert shown["protocol_version"] == CORE_CURRENT - 1
    assert shown["runner_version"]


def test_disconnected_runner_shows_offline_and_the_disconnect_is_audited(
    staging_runner: RunnerCredentials, core_link: Callable, api_get: Callable
) -> None:
    async def scenario() -> tuple[dict, list]:
        async with core_link(current_version=CORE_CURRENT) as link:
            await handshake(link.runner_end, staging_runner, CORE_CURRENT)
        runner = (await api_get("/api/runners/"))["runners"][0]
        return runner, (await api_get("/api/audit/"))["entries"]

    runner, entries = async_to_sync(scenario)()

    assert runner["state"] == "offline"
    actions = [entry["action"] for entry in entries]
    assert "runner.connect" in actions
    assert "runner.disconnect" in actions


def test_heartbeat_is_answered_with_the_same_correlation_id(
    staging_runner: RunnerCredentials, core_link: Callable
) -> None:
    async def scenario() -> object:
        async with core_link(current_version=CORE_CURRENT) as link:
            await handshake(link.runner_end, staging_runner, CORE_CURRENT)
            await link.runner_end.send(encode(Heartbeat(correlation_id="beat-1")))
            return decode(await link.runner_end.receive())

    assert async_to_sync(scenario)() == Heartbeat(correlation_id="beat-1")


def test_malformed_frame_after_welcome_is_refused_and_the_link_stays_open(
    staging_runner: RunnerCredentials, core_link: Callable
) -> None:
    async def scenario() -> tuple[object, object]:
        async with core_link(current_version=CORE_CURRENT) as link:
            await handshake(link.runner_end, staging_runner, CORE_CURRENT)
            await link.runner_end.send('{"type": "heartbeat"}')
            refusal = decode(await link.runner_end.receive())
            await link.runner_end.send(encode(Heartbeat(correlation_id="beat-2")))
            return refusal, decode(await link.runner_end.receive())

    refusal, reply = async_to_sync(scenario)()

    assert isinstance(refusal, Refusal)
    assert "correlation_id" in refusal.reason
    assert reply == Heartbeat(correlation_id="beat-2")
