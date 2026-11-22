"""Fixtures for the messaging tests: a fake messenger and the bot loop.

Every test here commits for real, because the Procrastinate worker reads jobs and records
from its own database connection.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fake_messenger import FakeMessenger

from ops_desk.messaging import configured
from ops_desk.messaging.bot import poll_once
from ops_desk.settings_store.models import SettingValue
from ops_desk.tenancy.models import Environment

STAGING_GROUP = "staging-group"


@pytest.fixture
def messenger(
    empty_job_queue: None, staging: Environment, monkeypatch: pytest.MonkeyPatch
) -> FakeMessenger:
    """The fake messenger, installed as the core's messenger for this test.

    `staging` posts to the chat group `STAGING_GROUP`.
    """
    SettingValue.objects.create(environment=staging, key="telegram_chat_id", value=STAGING_GROUP)
    fake = FakeMessenger()
    monkeypatch.setattr(configured, "messenger", lambda: fake)
    return fake


@pytest.fixture
def bot(messenger: FakeMessenger, run_jobs: Callable[[], None]) -> Callable[[], None]:
    """Run one pass of the bot loop over the fake inbox, then the jobs it queued."""

    def run() -> None:
        poll_once(messenger)
        run_jobs()

    return run
