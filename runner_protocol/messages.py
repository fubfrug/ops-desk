"""Versioned protocol messages and their JSON encoding.

Each WebSocket text frame holds one JSON object with a `type` field and the message fields.
Every message carries a `correlation_id`. A reply reuses the ID of the message it answers, so
calls and results can flow both ways on one connection at once.

The connection opens like this:

1. The core sends `Challenge` with a one-time nonce.
2. The runner sends `Hello` with its protocol version and a signature over the nonce.
3. The core answers `Welcome` (possibly with a warning) or `Refusal` with a reason, then
   closes the connection on refusal.

Bump `PROTOCOL_VERSION` on any change that an older peer cannot read. The core accepts the
current version and the two before it.

Version history:

1. The handshake, heartbeats, tool calls, tool results, and refusals.
2. Adds `ToolError`. A version 1 runner refuses every tool call, so a version 2 core can
   still serve it.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass, field, fields
from typing import Any, ClassVar

PROTOCOL_VERSION = 2
HEARTBEAT_INTERVAL_SECONDS = 15


def new_correlation_id() -> str:
    return uuid.uuid4().hex


class ProtocolError(ValueError):
    """A frame is not valid JSON, has an unknown type, or has wrong or missing fields."""


@dataclass(frozen=True)
class Challenge:
    """Core to runner, first frame. The runner signs `nonce` in its hello."""

    TYPE: ClassVar[str] = "challenge"
    nonce: str
    correlation_id: str = field(default_factory=new_correlation_id)


@dataclass(frozen=True)
class Hello:
    """Runner to core, answering the challenge. `runner_version` is the software version."""

    TYPE: ClassVar[str] = "hello"
    runner_id: str
    protocol_version: int
    runner_version: str
    signature: str
    correlation_id: str = field(default_factory=new_correlation_id)


@dataclass(frozen=True)
class Welcome:
    """Core to runner: the hello is accepted. `warning` is set when the runner is behind."""

    TYPE: ClassVar[str] = "welcome"
    protocol_version: int
    warning: str | None
    correlation_id: str = field(default_factory=new_correlation_id)


@dataclass(frozen=True)
class ToolCall:
    """Core to runner: run one tool with these arguments."""

    TYPE: ClassVar[str] = "tool_call"
    tool: str
    arguments: dict[str, Any]
    correlation_id: str = field(default_factory=new_correlation_id)


@dataclass(frozen=True)
class ToolResult:
    """Runner to core: the redacted output of the tool call with the same correlation ID."""

    TYPE: ClassVar[str] = "tool_result"
    output: str
    correlation_id: str = field(default_factory=new_correlation_id)


@dataclass(frozen=True)
class ToolError:
    """Runner to core: the tool call was allowed but failed, and why. The reason is redacted.

    A `Refusal` means the local policy said no. A `ToolError` means the policy said yes and
    the tool itself failed, for example because Prometheus could not be reached.
    """

    TYPE: ClassVar[str] = "tool_error"
    reason: str
    correlation_id: str = field(default_factory=new_correlation_id)


@dataclass(frozen=True)
class Refusal:
    """Either direction: the message with the same correlation ID is refused, and why."""

    TYPE: ClassVar[str] = "refusal"
    reason: str
    correlation_id: str = field(default_factory=new_correlation_id)


@dataclass(frozen=True)
class Heartbeat:
    """Either direction. The receiver answers with a heartbeat that has the same ID."""

    TYPE: ClassVar[str] = "heartbeat"
    correlation_id: str = field(default_factory=new_correlation_id)


type Message = Challenge | Hello | Welcome | ToolCall | ToolResult | ToolError | Refusal | Heartbeat

# Every answer the runner may give to a `ToolCall`.
type ToolReply = ToolResult | ToolError | Refusal

MESSAGE_TYPES: dict[str, type[Message]] = {
    message_class.TYPE: message_class
    for message_class in (
        Challenge,
        Hello,
        Welcome,
        ToolCall,
        ToolResult,
        ToolError,
        Refusal,
        Heartbeat,
    )
}

# The JSON types each annotated field type must decode to.
FIELD_JSON_TYPES: dict[str, tuple[type, ...]] = {
    "str": (str,),
    "int": (int,),
    "str | None": (str, type(None)),
    "dict[str, Any]": (dict,),
}


def encode(message: Message) -> str:
    return json.dumps({"type": message.TYPE, **asdict(message)})


def decode(text: str) -> Message:
    """Parse one frame.

    Raises:
        ProtocolError: the frame is malformed. The message says what is wrong.
    """
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        raise ProtocolError("frame is not JSON") from error
    if not isinstance(data, dict):
        raise ProtocolError("frame is not a JSON object")
    message_class = MESSAGE_TYPES.get(data.pop("type", None))
    if message_class is None:
        raise ProtocolError("frame has an unknown or missing type")
    check_fields(message_class, data)
    return message_class(**data)


def check_fields(message_class: type[Message], data: dict[str, object]) -> None:
    expected = {message_field.name: message_field for message_field in fields(message_class)}
    unknown = set(data) - set(expected)
    if unknown:
        raise ProtocolError(f"{message_class.TYPE} has unknown fields: {sorted(unknown)}")
    for name, message_field in expected.items():
        if name not in data:
            raise ProtocolError(f"{message_class.TYPE} is missing field {name!r}")
        value = data[name]
        allowed = FIELD_JSON_TYPES[str(message_field.type)]
        if isinstance(value, bool) or not isinstance(value, allowed):
            raise ProtocolError(f"{message_class.TYPE} field {name!r} has the wrong type")
