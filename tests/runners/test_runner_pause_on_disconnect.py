"""Pause on disconnect at the runner's protocol boundary: finish the step, hold, deliver later.

A scripted core drops the link while a slow SSH step runs, then a new link opens for the same
runner process. The runner must finish the step, hold its reply, and send it on the new link.
"""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path

from scripted_core import RunnerUnderTest, next_non_heartbeat

from runner.ssh_backend import SshRequest
from runner.toolbox import Toolbox, load_toolbox
from runner_protocol.messages import ToolCall, ToolResult, encode

POLICY = 'allowed_tools = ["ssh"]\n[credentials.ssh]\nhosts = ["web-1"]\n'
HELD_CREDENTIALS = '[ssh]\nendpoint = "ops-desk-ro"\nprivate_key = "held-key-41d0"\n'


class SlowSsh:
    """Blocks each request until the test releases it, so a link can drop mid-step."""

    def __init__(self) -> None:
        self.started = threading.Event()
        self.release = threading.Event()
        self.finished: list[str] = []

    def run(self, request: SshRequest) -> str:
        self.started.set()
        self.release.wait(timeout=5)
        self.finished.append(request.command)
        return f"output of {request.command} (key held-key-41d0)"


def slow_toolbox(tmp_path: Path, ssh: SlowSsh) -> Toolbox:
    (tmp_path / "policy.toml").write_text(POLICY)
    (tmp_path / "held.toml").write_text(HELD_CREDENTIALS)
    return load_toolbox(tmp_path / "policy.toml", tmp_path / "held.toml", ssh=ssh)


def ssh_call(command: str, correlation_id: str) -> ToolCall:
    arguments = {"host": "web-1", "command": command}
    return ToolCall(tool="ssh", arguments=arguments, correlation_id=correlation_id)


async def wait_until_held(runner: RunnerUnderTest, count: int) -> None:
    while len(runner.outbox.held) < count:
        await asyncio.sleep(0.01)


def test_step_in_flight_finishes_after_the_drop_and_its_reply_arrives_on_reconnect(
    tmp_path: Path,
) -> None:
    ssh = SlowSsh()
    runner = RunnerUnderTest(slow_toolbox(tmp_path, ssh))

    async def scenario() -> object:
        async with asyncio.timeout(5):
            first_link = await runner.connect()
            await first_link.send(encode(ssh_call("uptime", "call-1")))
            await asyncio.to_thread(ssh.started.wait, 5)
            await runner.disconnect(first_link)
            ssh.release.set()
            await wait_until_held(runner, 1)
            second_link = await runner.connect()
            reply = await next_non_heartbeat(second_link)
            await runner.disconnect(second_link)
            return reply

    reply = asyncio.run(scenario())

    assert ssh.finished == ["uptime"]
    assert reply == ToolResult("output of uptime (key [REDACTED:held-credential])", "call-1")


def test_step_that_finishes_after_the_reconnect_replies_on_the_new_link(tmp_path: Path) -> None:
    ssh = SlowSsh()
    runner = RunnerUnderTest(slow_toolbox(tmp_path, ssh))

    async def scenario() -> object:
        async with asyncio.timeout(5):
            first_link = await runner.connect()
            await first_link.send(encode(ssh_call("df -h", "call-1")))
            await asyncio.to_thread(ssh.started.wait, 5)
            await runner.disconnect(first_link)
            second_link = await runner.connect()
            ssh.release.set()
            reply = await next_non_heartbeat(second_link)
            await runner.disconnect(second_link)
            return reply

    reply = asyncio.run(scenario())

    assert isinstance(reply, ToolResult)
    assert reply.correlation_id == "call-1"
    assert runner.outbox.held == []


def test_every_held_reply_is_delivered_on_reconnect(tmp_path: Path) -> None:
    ssh = SlowSsh()
    runner = RunnerUnderTest(slow_toolbox(tmp_path, ssh))

    async def scenario() -> list[object]:
        async with asyncio.timeout(5):
            first_link = await runner.connect()
            await first_link.send(encode(ssh_call("uptime", "call-1")))
            await first_link.send(encode(ssh_call("free -m", "call-2")))
            await asyncio.to_thread(ssh.started.wait, 5)
            await runner.disconnect(first_link)
            ssh.release.set()
            await wait_until_held(runner, 2)
            second_link = await runner.connect()
            replies = [await next_non_heartbeat(second_link) for _ in range(2)]
            await runner.disconnect(second_link)
            return replies

    replies = asyncio.run(scenario())

    assert sorted(ssh.finished) == ["free -m", "uptime"]
    assert {reply.correlation_id for reply in replies} == {"call-1", "call-2"}
    assert runner.outbox.held == []
