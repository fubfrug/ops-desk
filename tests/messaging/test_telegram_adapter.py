"""The Telegram adapter's glue: Bot API calls in, seam values out. No real network calls."""

from __future__ import annotations

import io
import urllib.error
from dataclasses import dataclass, field

import pytest

from ops_desk.messaging.seam import IncomingMessage, MessengerUnavailableError
from ops_desk.messaging.telegram import HttpBotApi, TelegramMessenger

CHAT_ID = "-100123"


@dataclass
class ScriptedBotApi:
    """Records each call and answers from `results`, one per call."""

    results: list[object] = field(default_factory=list)
    calls: list[tuple[str, dict[str, object]]] = field(default_factory=list)

    def call(self, method: str, params: dict[str, object]) -> object:
        self.calls.append((method, params))
        return self.results.pop(0) if self.results else True


def text_update(update_id: int, **message: object) -> dict[str, object]:
    base = {"message_id": 1, "from": {"id": 42, "is_bot": False}, "chat": {"id": -100123}}
    return {"update_id": update_id, "message": base | message}


def test_create_topic_returns_chat_and_thread() -> None:
    bot_api = ScriptedBotApi(results=[{"message_thread_id": 7, "name": "x"}])

    conversation = TelegramMessenger(bot_api, CHAT_ID).create_topic("#1 " + "x" * 300)

    assert conversation == "-100123/7"
    method, params = bot_api.calls[0]
    assert method == "createForumTopic"
    assert len(params["name"]) == 128


@pytest.mark.parametrize(("notify", "silent"), [(True, False), (False, True)])
def test_post_to_a_topic_sets_thread_and_silence(notify: bool, silent: bool) -> None:
    bot_api = ScriptedBotApi()

    TelegramMessenger(bot_api, CHAT_ID).post("-100123/7", "hello", notify=notify)

    assert bot_api.calls == [
        (
            "sendMessage",
            {
                "chat_id": "-100123",
                "text": "hello",
                "disable_notification": silent,
                "message_thread_id": 7,
            },
        )
    ]


def test_post_to_a_direct_chat_has_no_thread() -> None:
    bot_api = ScriptedBotApi()

    TelegramMessenger(bot_api, CHAT_ID).post("42", "linked")

    assert "message_thread_id" not in bot_api.calls[0][1]


def test_receive_maps_text_messages_and_confirms_them_next_time() -> None:
    updates = [
        text_update(10, text="in topic", is_topic_message=True, message_thread_id=7),
        text_update(11, text="/link ABC", chat={"id": 42}),
        text_update(12, photo=[{}]),
        text_update(13, text="from a bot", **{"from": {"id": 5, "is_bot": True}}),
    ]
    bot_api = ScriptedBotApi(results=[updates, []])
    messenger = TelegramMessenger(bot_api, CHAT_ID)

    messages = messenger.receive()
    messenger.receive()

    assert messages == [
        IncomingMessage("42", "-100123/7", "in topic"),
        IncomingMessage("42", "42", "/link ABC"),
    ]
    assert bot_api.calls[1][1]["offset"] == 14


def test_a_failed_call_never_shows_the_token(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(request: object, timeout: float) -> object:
        body = io.BytesIO(b'{"ok": false, "description": "Unauthorized"}')
        raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {}, body)

    monkeypatch.setattr("urllib.request.urlopen", refuse)

    with pytest.raises(MessengerUnavailableError) as raised:
        HttpBotApi("123:secret-token").call("getMe", {})

    assert "secret-token" not in str(raised.value)
    assert "401" in str(raised.value)
    assert raised.value.__cause__ is None
    assert raised.value.__suppress_context__ is True
