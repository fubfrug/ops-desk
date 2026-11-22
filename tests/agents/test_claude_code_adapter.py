"""The Claude Code adapter, run against a stand-in `claude` script. Real Claude Code never runs.

The stand-in records what it was given and prints `stream-json` events like Claude Code's.
"""

from __future__ import annotations

import json
import stat
import sys
import time
from pathlib import Path

import pytest

from ops_desk.agents.claude_code import ClaudeCodeRuntime
from ops_desk.agents.runtime import AgentRuntimeError, SessionRequest

SESSION_TOKEN = "session-token-for-tests"
API_KEY = "api-key-for-tests"

ANSWERING_SCRIPT = """
import json, os, sys
from pathlib import Path

record = {
    "argv": sys.argv[1:],
    "prompt": sys.stdin.read(),
    "api_key": os.environ.get("ANTHROPIC_API_KEY"),
    "home": os.environ.get("HOME"),
}
config_path = sys.argv[sys.argv.index("--mcp-config") + 1]
record["mcp_config"] = json.loads(Path(config_path).read_text())
record["mcp_config_mode"] = oct(os.stat(config_path).st_mode & 0o777)
Path("RECORD_PATH").write_text(json.dumps(record))
print(json.dumps({"type": "system", "subtype": "init"}))
answer = 'Done.\\n```json\\n{"findings": "disk full", "confidence": "high"}\\n```'
usage = {"input_tokens": 1000, "output_tokens": 200}
print(json.dumps({"type": "result", "subtype": "success", "result": answer, "usage": usage}))
"""

SLEEPING_SCRIPT = """
import json, sys, time
sys.stdin.read()
print(json.dumps({"type": "system", "subtype": "init"}), flush=True)
time.sleep(60)
"""

# Claude Code repeats a message's usage on each event for that message, one per content block.
WORKING_SCRIPT = """
import json, sys, time
sys.stdin.read()
def assistant(message_id, input_tokens, output_tokens):
    usage = {"input_tokens": input_tokens, "output_tokens": output_tokens}
    message = {"id": message_id, "usage": usage}
    print(json.dumps({"type": "assistant", "message": message}), flush=True)
assistant("msg-1", 1000, 50)
assistant("msg-1", 1000, 50)
assistant("msg-2", 300, 20)
time.sleep(60)
"""


def stand_in_claude(directory: Path, body: str) -> Path:
    script = directory / "claude"
    script.write_text(f"#!{sys.executable}\n{body}")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return script


def session_request() -> SessionRequest:
    return SessionRequest(
        prompt="Triage case #7.",
        mcp_url="http://core.test/mcp/cases/7/",
        session_token=SESSION_TOKEN,
        model="sonnet",
        token_budget=200_000,
        time_budget_seconds=900,
    )


def test_a_session_runs_claude_with_the_case_mcp_server_and_returns_its_result(
    tmp_path: Path,
) -> None:
    record_file = tmp_path / "record.json"
    script = ANSWERING_SCRIPT.replace("RECORD_PATH", str(record_file))
    runtime = ClaudeCodeRuntime(binary=str(stand_in_claude(tmp_path, script)), api_key=API_KEY)

    outcome = runtime.start(session_request()).wait()

    assert outcome.result == {"findings": "disk full", "confidence": "high"}
    assert outcome.tokens_used == 1200
    assert '"type": "result"' in outcome.transcript
    record = json.loads(record_file.read_text())
    assert record["prompt"] == "Triage case #7."
    assert record["api_key"] == API_KEY
    assert SESSION_TOKEN not in " ".join(record["argv"])
    assert {"--print", "--strict-mcp-config", "--model", "sonnet"} <= set(record["argv"])
    server = record["mcp_config"]["mcpServers"]["ops-desk"]
    assert server["url"] == "http://core.test/mcp/cases/7/"
    assert server["headers"] == {"Authorization": f"Bearer {SESSION_TOKEN}"}
    assert record["mcp_config_mode"] == "0o600"
    assert not Path(record["home"]).exists()


def test_stop_ends_a_running_session_with_what_it_has(tmp_path: Path) -> None:
    runtime = ClaudeCodeRuntime(
        binary=str(stand_in_claude(tmp_path, SLEEPING_SCRIPT)), api_key=API_KEY
    )
    session = runtime.start(session_request())
    deadline = time.monotonic() + 5
    while not session.lines and time.monotonic() < deadline:
        time.sleep(0.01)  # Wait until the stand-in has printed its first event.

    outcome = session.stop()

    assert outcome.result is None
    assert '"subtype": "init"' in outcome.transcript


def test_a_missing_binary_or_api_key_is_a_runtime_error(tmp_path: Path) -> None:
    with pytest.raises(AgentRuntimeError, match="could not start"):
        ClaudeCodeRuntime(binary=str(tmp_path / "missing"), api_key=API_KEY).start(
            session_request()
        )
    with pytest.raises(AgentRuntimeError, match="ANTHROPIC_API_KEY"):
        ClaudeCodeRuntime(binary="claude", api_key="").start(session_request())


def test_the_api_key_and_token_stay_out_of_the_runtime_repr() -> None:
    text = repr(ClaudeCodeRuntime(binary="claude", api_key=API_KEY)) + repr(session_request())

    assert API_KEY not in text
    assert SESSION_TOKEN not in text


def test_a_running_session_reports_its_tokens_so_far(tmp_path: Path) -> None:
    runtime = ClaudeCodeRuntime(
        binary=str(stand_in_claude(tmp_path, WORKING_SCRIPT)), api_key=API_KEY
    )
    session = runtime.start(session_request())
    deadline = time.monotonic() + 5
    while session.tokens_so_far() < 1370 and time.monotonic() < deadline:
        time.sleep(0.01)

    still_running = not session.wait_for_end(timeout_seconds=0.1)
    tokens = session.tokens_so_far()
    session.stop()

    assert still_running
    assert tokens == 1370
