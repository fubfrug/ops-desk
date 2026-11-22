"""Runner evidence tools at the protocol boundary: policy, redaction, and the PromQL tool.

A scripted core sends `ToolCall` frames to a real runner session over an in-memory link. The
runner loads its policy and held credentials from files, and a fake Prometheus stands in for
the real one.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from runner.credentials import RunnerCredentials
from runner.evidence_backends import EvidenceBackendError, PromqlRequest
from runner.policy import PolicyFileError
from runner.session import run_session
from runner.toolbox import Toolbox, load_toolbox
from runner_protocol.messages import (
    Challenge,
    Heartbeat,
    Hello,
    Refusal,
    ToolCall,
    ToolError,
    ToolResult,
    Welcome,
    decode,
    encode,
)
from runner_protocol.transport import InMemoryTransport, memory_transport_pair

CREDENTIALS = RunnerCredentials("12", "http://core.test", Ed25519PrivateKey.generate())
PROMETHEUS_URL = "http://prometheus.test:9090"
PROMETHEUS_TOKEN = "prom-token-5f1e9c2a"

POLICY = f"""
allowed_tools = ["promql"]

[credentials.prometheus]
endpoints = ["{PROMETHEUS_URL}"]
"""

HELD_CREDENTIALS = f"""
[prometheus]
endpoint = "{PROMETHEUS_URL}"
bearer_token = "{PROMETHEUS_TOKEN}"
"""


class FakePrometheus:
    """Records each request and answers with a fixed body, or fails if `failure` is set."""

    def __init__(self, body: str = '{"status":"success"}', failure: str | None = None) -> None:
        self.body = body
        self.failure = failure
        self.requests: list[PromqlRequest] = []

    def query(self, request: PromqlRequest) -> str:
        self.requests.append(request)
        if self.failure is not None:
            raise EvidenceBackendError(self.failure)
        return self.body


def toolbox_from_files(tmp_path: Path, prometheus: FakePrometheus, policy: str = POLICY) -> Toolbox:
    policy_file = tmp_path / "policy.toml"
    policy_file.write_text(policy)
    credentials_file = tmp_path / "credentials.toml"
    credentials_file.write_text(HELD_CREDENTIALS)
    return load_toolbox(policy_file, credentials_file, prometheus=prometheus)


async def welcome_runner(core_end: InMemoryTransport) -> None:
    await core_end.send(encode(Challenge(nonce="nonce")))
    hello = decode(await core_end.receive())
    assert isinstance(hello, Hello)
    await core_end.send(encode(Welcome(hello.protocol_version, None, hello.correlation_id)))


async def next_non_heartbeat(core_end: InMemoryTransport) -> object:
    while True:
        message = decode(await core_end.receive())
        if not isinstance(message, Heartbeat):
            return message


def call_runner(toolbox: Toolbox, call: ToolCall) -> object:
    """Send one tool call to a runner session and return its reply."""

    async def scenario() -> object:
        core_end, runner_end = memory_transport_pair()
        session = asyncio.create_task(run_session(runner_end, CREDENTIALS, 60, toolbox))
        try:
            async with asyncio.timeout(5):
                await welcome_runner(core_end)
                await core_end.send(encode(call))
                return await next_non_heartbeat(core_end)
        finally:
            await core_end.close("script finished")
            with pytest.raises(Exception, match="script finished"):
                await session

    return asyncio.run(scenario())


def promql_call(**arguments: object) -> ToolCall:
    return ToolCall(tool="promql", arguments=arguments, correlation_id="call-1")


def test_allowed_promql_call_returns_the_backend_output(tmp_path: Path) -> None:
    prometheus = FakePrometheus(body='{"status":"success","data":{"result":[]}}')

    reply = call_runner(toolbox_from_files(tmp_path, prometheus), promql_call(query="up"))

    assert reply == ToolResult('{"status":"success","data":{"result":[]}}', "call-1")
    [request] = prometheus.requests
    assert request.endpoint == PROMETHEUS_URL
    assert request.path == "/api/v1/query"
    assert request.parameters == {"query": "up"}
    assert request.credential.name == "prometheus"


def test_range_query_uses_the_range_api(tmp_path: Path) -> None:
    prometheus = FakePrometheus()
    call = promql_call(
        query="up", start="2026-11-22T10:00:00Z", end="2026-11-22T11:00:00Z", step="60s"
    )

    call_runner(toolbox_from_files(tmp_path, prometheus), call)

    [request] = prometheus.requests
    assert request.path == "/api/v1/query_range"
    assert request.parameters["step"] == "60s"


def test_tool_missing_from_the_policy_is_refused_and_logged(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    prometheus = FakePrometheus()
    toolbox = toolbox_from_files(tmp_path, prometheus, policy="allowed_tools = []\n")

    with caplog.at_level(logging.WARNING, logger="runner"):
        reply = call_runner(toolbox, promql_call(query="up"))

    assert isinstance(reply, Refusal)
    assert reply.correlation_id == "call-1"
    assert "not allowed by the local policy" in reply.reason
    assert prometheus.requests == []
    assert "Refused tool call call-1" in caplog.text


def test_unknown_tool_is_refused(tmp_path: Path) -> None:
    call = ToolCall(tool="shell", arguments={"command": "id"}, correlation_id="call-1")

    reply = call_runner(toolbox_from_files(tmp_path, FakePrometheus()), call)

    assert isinstance(reply, Refusal)
    assert "shell" in reply.reason


def test_endpoint_the_credential_may_not_reach_is_refused_and_logged(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    prometheus = FakePrometheus()
    call = promql_call(query="up", endpoint="http://attacker.test")

    with caplog.at_level(logging.WARNING, logger="runner"):
        reply = call_runner(toolbox_from_files(tmp_path, prometheus), call)

    assert isinstance(reply, Refusal)
    assert "may not reach http://attacker.test" in reply.reason
    assert prometheus.requests == []
    assert "Refused tool call call-1" in caplog.text


def test_held_credential_whose_own_endpoint_is_not_allowed_is_refused(tmp_path: Path) -> None:
    policy = 'allowed_tools = ["promql"]\n[credentials.prometheus]\nendpoints = []\n'
    prometheus = FakePrometheus()

    reply = call_runner(toolbox_from_files(tmp_path, prometheus, policy), promql_call(query="up"))

    assert isinstance(reply, Refusal)
    assert prometheus.requests == []


def test_missing_policy_file_refuses_every_tool(tmp_path: Path) -> None:
    credentials_file = tmp_path / "credentials.toml"
    credentials_file.write_text(HELD_CREDENTIALS)
    toolbox = load_toolbox(tmp_path / "absent.toml", credentials_file, prometheus=FakePrometheus())

    reply = call_runner(toolbox, promql_call(query="up"))

    assert isinstance(reply, Refusal)


def test_malformed_policy_file_stops_the_runner_from_starting(tmp_path: Path) -> None:
    with pytest.raises(PolicyFileError, match="allowed_tools"):
        toolbox_from_files(tmp_path, FakePrometheus(), policy='allowed_tools = "promql"\n')


def test_known_secret_patterns_are_redacted_and_marked(tmp_path: Path) -> None:
    body = (
        "key AKIAIOSFODNN7EXAMPLE end\n"
        "-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXk=\n-----END OPENSSH PRIVATE KEY-----\n"
        "Authorization: Bearer abc.def-ghi\n"
        "password=hunter2xyz"
    )

    reply = call_runner(toolbox_from_files(tmp_path, FakePrometheus(body)), promql_call(query="up"))

    assert isinstance(reply, ToolResult)
    assert "AKIAIOSFODNN7EXAMPLE" not in reply.output
    assert "b3BlbnNzaC1rZXk" not in reply.output
    assert "abc.def-ghi" not in reply.output
    assert "hunter2xyz" not in reply.output
    assert "key [REDACTED:aws-access-key] end" in reply.output
    assert "[REDACTED:private-key]" in reply.output
    assert "Authorization: Bearer [REDACTED:bearer-token]" in reply.output
    assert "password=[REDACTED:password-assignment]" in reply.output


def test_values_of_held_credentials_are_redacted_and_marked(tmp_path: Path) -> None:
    body = f'{{"labels":{{"note":"token is {PROMETHEUS_TOKEN} here"}}}}'

    reply = call_runner(toolbox_from_files(tmp_path, FakePrometheus(body)), promql_call(query="up"))

    assert isinstance(reply, ToolResult)
    assert PROMETHEUS_TOKEN not in reply.output
    assert "token is [REDACTED:held-credential] here" in reply.output


def test_backend_failure_is_a_redacted_tool_error(tmp_path: Path) -> None:
    prometheus = FakePrometheus(failure=f"HTTP 401 for token {PROMETHEUS_TOKEN}")

    reply = call_runner(toolbox_from_files(tmp_path, prometheus), promql_call(query="up"))

    assert isinstance(reply, ToolError)
    assert reply.correlation_id == "call-1"
    assert PROMETHEUS_TOKEN not in reply.reason
    assert "[REDACTED:held-credential]" in reply.reason


def test_promql_call_without_a_query_is_a_tool_error(tmp_path: Path) -> None:
    prometheus = FakePrometheus()

    reply = call_runner(toolbox_from_files(tmp_path, prometheus), promql_call(time="now"))

    assert isinstance(reply, ToolError)
    assert "query" in reply.reason
    assert prometheus.requests == []
