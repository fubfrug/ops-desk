"""The Claude Code adapter for the agent runtime seam: headless `claude -p` in a subprocess.

Each session runs in its own empty temporary directory, which is also its `HOME`, so no
host login, settings, or project files leak in. The session token goes into an MCP config
file readable only by this user, never onto the command line, where `ps` would show it.
The API key reaches the child through its environment only.

The agent may use only the core's MCP tools: `--strict-mcp-config` ignores every other MCP
server, and Claude Code's own tools that could change or reach anything are disallowed.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path

from ops_desk.agents.runtime import AgentRuntimeError, SessionOutcome, SessionRequest

logger = logging.getLogger(__name__)

MCP_SERVER_NAME = "ops-desk"
DISALLOWED_TOOLS = "Bash,Edit,Write,NotebookEdit,WebFetch,WebSearch,Task"
STOP_GRACE_SECONDS = 10


def claude_command(binary: str, model: str, mcp_config: Path) -> list[str]:
    """The `claude` command line. It carries no secret."""
    return [
        binary,
        "--print",
        "--output-format",
        "stream-json",
        "--verbose",
        "--model",
        model,
        "--mcp-config",
        str(mcp_config),
        "--strict-mcp-config",
        "--allowedTools",
        f"mcp__{MCP_SERVER_NAME}",
        "--disallowedTools",
        DISALLOWED_TOOLS,
    ]


def write_mcp_config(directory: Path, request: SessionRequest) -> Path:
    server = {
        "type": "http",
        "url": request.mcp_url,
        "headers": {"Authorization": f"Bearer {request.session_token}"},
    }
    path = directory / "mcp.json"
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as config_file:
        json.dump({"mcpServers": {MCP_SERVER_NAME: server}}, config_file)
    return path


def result_from_text(text: str) -> dict[str, object] | None:
    """The JSON object in the agent's final message, or None if it holds none.

    The prompt asks for one JSON object and nothing after it. A model may still wrap it in a
    Markdown code fence, so this takes the span from the first `{` to the last `}`.
    """
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end < start:
        return None
    try:
        parsed = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def outcome_from_stream(lines: list[str]) -> SessionOutcome:
    """Read Claude Code's `stream-json` output. The last `result` event holds the answer."""
    final: dict[str, object] = {}
    for line in lines:
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue  # stderr lines are mixed in; they stay in the transcript only.
        if isinstance(event, dict) and event.get("type") == "result":
            final = event
    usage = final.get("usage") or {}
    tokens = int(usage.get("input_tokens", 0)) + int(usage.get("output_tokens", 0))
    return SessionOutcome(
        result=result_from_text(str(final.get("result", ""))),
        transcript="".join(lines),
        tokens_used=tokens,
    )


def tokens_in_stream(lines: list[str]) -> int:
    """Input and output tokens over the `assistant` events so far, each message counted once.

    Claude Code repeats a message's usage on every event for that message, so this keys the
    count by message ID. It matches the final `result` event's count closely enough for a
    budget check, which is all it is for.
    """
    usage_by_message: dict[str, int] = {}
    for line in lines:
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict) or event.get("type") != "assistant":
            continue
        message = event.get("message") or {}
        usage = message.get("usage") or {}
        tokens = int(usage.get("input_tokens", 0)) + int(usage.get("output_tokens", 0))
        usage_by_message[str(message.get("id"))] = tokens
    return sum(usage_by_message.values())


@dataclass
class ClaudeCodeSession:
    """One running `claude` process, with a thread that collects its output."""

    process: subprocess.Popen[str]
    directory: Path
    lines: list[str] = field(default_factory=list)
    reader: threading.Thread | None = None

    def collect(self, prompt: str) -> None:
        self.reader = threading.Thread(target=self.read_output, args=(prompt,), daemon=True)
        self.reader.start()

    def read_output(self, prompt: str) -> None:
        try:
            self.process.stdin.write(prompt)
            self.process.stdin.close()
        except BrokenPipeError:
            logger.warning(f"Claude Code (pid {self.process.pid}) exited before reading its prompt")
        self.lines.extend(self.process.stdout)

    def wait_for_end(self, timeout_seconds: float) -> bool:
        try:
            self.process.wait(timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            return False
        return True

    def tokens_so_far(self) -> int:
        return tokens_in_stream(list(self.lines))

    def wait(self) -> SessionOutcome:
        self.process.wait()
        return self.finish()

    def stop(self) -> SessionOutcome:
        self.process.terminate()
        try:
            self.process.wait(timeout=STOP_GRACE_SECONDS)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        return self.finish()

    def finish(self) -> SessionOutcome:
        if self.reader is not None:
            self.reader.join()
        shutil.rmtree(self.directory, ignore_errors=True)
        if self.process.returncode != 0:
            logger.warning(f"Claude Code exited with code {self.process.returncode}")
        return outcome_from_stream(self.lines)


@dataclass(frozen=True)
class ClaudeCodeRuntime:
    """Starts headless Claude Code with the request's API key, which it never logs."""

    binary: str

    def start(self, request: SessionRequest) -> ClaudeCodeSession:
        if not request.api_key:
            raise AgentRuntimeError("the environment has no Anthropic API key (ADR 0022)")
        directory = Path(tempfile.mkdtemp(prefix="ops-desk-agent-"))
        command = claude_command(self.binary, request.model, write_mcp_config(directory, request))
        try:
            process = subprocess.Popen(
                command,
                cwd=directory,
                env=child_environment(directory, request.api_key),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
        except OSError as error:
            shutil.rmtree(directory, ignore_errors=True)
            raise AgentRuntimeError(f"could not start {self.binary!r}: {error}") from error
        session = ClaudeCodeSession(process, directory)
        session.collect(request.prompt)
        return session


def child_environment(directory: Path, api_key: str) -> dict[str, str]:
    """Claude Code's whole environment: only what it needs, and one environment's API key."""
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(directory),
        "ANTHROPIC_API_KEY": api_key,
        "DISABLE_AUTOUPDATER": "1",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    }
