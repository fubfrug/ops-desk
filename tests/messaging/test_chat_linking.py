"""A user links a chat account by sending the bot a one-time code."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta

import pytest
from django.contrib.auth.models import User
from django.test import Client
from fake_messenger import FakeMessenger

CODES_URL = "/api/chat-links/codes/"
LINKS_URL = "/api/chat-links/"


def new_code(client: Client, user: User) -> str:
    client.force_login(user)
    response = client.post(CODES_URL)
    assert response.status_code == 201
    return response.json()["code"]


def test_sending_a_code_links_the_account(
    client: Client, messenger: FakeMessenger, bot: Callable[[], None], staging_user: User
) -> None:
    code = new_code(client, staging_user)
    messenger.send("tg-42", "dm-42", f"/link {code}")

    bot()

    [reply] = messenger.posts_to("dm-42")
    assert "stella" in reply.text
    links = client.get(LINKS_URL).json()["links"]
    assert [(link["provider"], link["external_id"]) for link in links] == [("fake", "tg-42")]


def test_a_code_works_only_once(
    client: Client,
    messenger: FakeMessenger,
    bot: Callable[[], None],
    staging_user: User,
    production_user: User,
) -> None:
    code = new_code(client, staging_user)
    messenger.send("tg-42", "dm-42", f"/link {code}")
    messenger.send("tg-77", "dm-77", f"/link {code}")

    bot()

    [refusal] = messenger.posts_to("dm-77")
    assert "not valid" in refusal.text
    assert [link["external_id"] for link in client.get(LINKS_URL).json()["links"]] == ["tg-42"]


@pytest.mark.parametrize("text", ["/link", "/link WRONG-CODE"])
def test_a_wrong_code_links_nothing(
    client: Client,
    messenger: FakeMessenger,
    bot: Callable[[], None],
    staging_user: User,
    text: str,
) -> None:
    new_code(client, staging_user)
    messenger.send("tg-42", "dm-42", text)

    bot()

    [refusal] = messenger.posts_to("dm-42")
    assert "not valid" in refusal.text
    assert client.get(LINKS_URL).json()["links"] == []


def test_an_expired_code_links_nothing(
    client: Client,
    messenger: FakeMessenger,
    bot: Callable[[], None],
    staging_user: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client.force_login(staging_user)
    issued = client.post(CODES_URL).json()
    code = issued["code"]
    later = datetime.fromisoformat(issued["expires_at"]) + timedelta(seconds=1)
    monkeypatch.setattr("django.utils.timezone.now", lambda: later)
    messenger.send("tg-42", "dm-42", f"/link {code}")

    bot()

    assert "not valid" in messenger.posts_to("dm-42")[0].text
    assert client.get(LINKS_URL).json()["links"] == []


def test_codes_need_login(client: Client, messenger: FakeMessenger) -> None:
    assert client.post(CODES_URL).status_code == 401


def test_the_chat_links_page_shows_a_new_code_that_links(
    client: Client, messenger: FakeMessenger, bot: Callable[[], None], staging_user: User
) -> None:
    client.force_login(staging_user)
    assert b"No chat account is linked" in client.get("/chat-links/").content

    page = client.post("/chat-links/").content.decode()

    code = page.split("<code>")[1].split("</code>")[0]
    messenger.send("tg-42", "dm-42", f"/link {code.lower()}")
    bot()
    assert "fake account tg-42" in client.get("/chat-links/").content.decode()
