"""Dead runbook links at the core's HTTP seam (#13): a draft replaces an annotation the agent
found dead, and a later alert with the same dead annotation shows the draft.

The agent reports a dead link by calling `open_runbook_pr`. When a draft for the alert is
already open or merged, the core opens no second PR: it records the dead link against that
draft instead (ADR 0020).
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from django.contrib.auth.models import User
from django.test import Client
from mcp_scenarios import FakeRunner
from runbook_draft_scenarios import (
    DEAD_RUNBOOK,
    DRAFT_URL,
    FORGEJO,
    MAIN_URL,
    PR_URL,
    annotate,
    open_pr_as_agent,
    runbook_on_alert,
    runner_that_opens_prs,
)

from ops_desk.alerts.models import Alert
from ops_desk.runbooks.drafts import settle_draft
from ops_desk.runbooks.models import RunbookDraft
from ops_desk.tenancy.identity import SystemTimer
from runner.credentials import RunnerCredentials

OTHER_DEAD_RUNBOOK = f"{FORGEJO}/src/branch/main/runbooks/moved-away.md"


def test_a_draft_replaces_a_dead_runbook_link_on_the_alert(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    staging_user: User,
    staging_alert: Alert,
    client: Client,
) -> None:
    annotate(staging_alert, DEAD_RUNBOOK)
    runner = FakeRunner(staging_runner, reply=runner_that_opens_prs)

    answer = open_pr_as_agent(core_link, runner, staging_alert)

    assert answer["result"]["isError"] is False
    assert runbook_on_alert(client, staging_user, staging_alert) == {
        "url": DRAFT_URL,
        "label": "draft, unreviewed",
        "pull_request_url": PR_URL,
    }
    entries = client.get("/api/audit/").json()["entries"]
    [opened] = [entry for entry in entries if entry["action"] == "alert.runbook_draft_opened"]
    assert opened["payload"]["replaces_url"] == DEAD_RUNBOOK


def test_a_later_alert_with_the_same_dead_link_shows_the_draft(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    staging_user: User,
    staging_alert: Alert,
    client: Client,
) -> None:
    annotate(staging_alert, DEAD_RUNBOOK)
    runner = FakeRunner(staging_runner, reply=runner_that_opens_prs)
    open_pr_as_agent(core_link, runner, staging_alert)
    later_alert = Alert.objects.create(
        environment=staging_alert.environment, title="HighLoad on web-2", alert_name="HighLoad"
    )
    annotate(later_alert, DEAD_RUNBOOK)

    assert runbook_on_alert(client, staging_user, later_alert)["url"] == DRAFT_URL


def test_a_working_runbook_link_still_wins_over_a_draft_that_replaced_another(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    staging_user: User,
    staging_alert: Alert,
    client: Client,
) -> None:
    annotate(staging_alert, DEAD_RUNBOOK)
    runner = FakeRunner(staging_runner, reply=runner_that_opens_prs)
    open_pr_as_agent(core_link, runner, staging_alert)
    later_alert = Alert.objects.create(
        environment=staging_alert.environment, title="HighLoad on web-3", alert_name="HighLoad"
    )
    annotate(later_alert, MAIN_URL)

    assert runbook_on_alert(client, staging_user, later_alert)["url"] == MAIN_URL


def later_high_load_alert(earlier: Alert, runbook_url: str) -> Alert:
    later = Alert.objects.create(
        environment=earlier.environment, title="HighLoad on web-9", alert_name="HighLoad"
    )
    return annotate(later, runbook_url)


def merge_the_draft() -> None:
    draft = RunbookDraft.objects.get()
    settle_draft(SystemTimer(job="test"), draft.pk, "closed", merged=True)


@pytest.mark.parametrize(
    ("first_annotation", "settle", "expected_url"),
    [
        ("", None, DRAFT_URL),
        ("", merge_the_draft, MAIN_URL),
        (DEAD_RUNBOOK, None, DRAFT_URL),
        (DEAD_RUNBOOK, merge_the_draft, MAIN_URL),
    ],
    ids=["no-annotation-open", "no-annotation-merged", "other-dead-open", "other-dead-merged"],
)
def test_a_different_dead_link_behind_an_existing_draft_shows_that_draft(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    staging_user: User,
    staging_alert: Alert,
    client: Client,
    first_annotation: str,
    settle: Callable[[], None] | None,
    expected_url: str,
) -> None:
    annotate(staging_alert, first_annotation)
    runner = FakeRunner(staging_runner, reply=runner_that_opens_prs)
    open_pr_as_agent(core_link, runner, staging_alert)
    if settle is not None:
        settle()
    later_alert = later_high_load_alert(staging_alert, OTHER_DEAD_RUNBOOK)

    answer = open_pr_as_agent(core_link, runner, later_alert)

    assert len(runner.calls) == 1
    text = answer["result"]["content"][0]["text"]
    assert OTHER_DEAD_RUNBOOK in text
    assert runbook_on_alert(client, staging_user, later_alert)["url"] == expected_url
    the_next_alert = later_high_load_alert(staging_alert, OTHER_DEAD_RUNBOOK)
    assert runbook_on_alert(client, staging_user, the_next_alert)["url"] == expected_url


def test_a_dead_link_recorded_behind_a_draft_is_audited_on_the_alert(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    staging_alert: Alert,
    staging_user: User,
    client: Client,
) -> None:
    runner = FakeRunner(staging_runner, reply=runner_that_opens_prs)
    open_pr_as_agent(core_link, runner, staging_alert)
    later_alert = later_high_load_alert(staging_alert, OTHER_DEAD_RUNBOOK)

    open_pr_as_agent(core_link, runner, later_alert)

    client.force_login(staging_user)
    entries = client.get("/api/audit/").json()["entries"]
    [recorded] = [entry for entry in entries if entry["action"] == "alert.runbook_link_dead"]
    assert recorded["target"]["id"] == str(later_alert.pk)
    assert recorded["payload"]["replaces_url"] == OTHER_DEAD_RUNBOOK
    assert recorded["payload"]["url"] == DRAFT_URL
    assert recorded["payload"]["pull_request_url"] == PR_URL


def test_a_working_link_still_wins_after_another_dead_link_was_recorded(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    staging_user: User,
    staging_alert: Alert,
    client: Client,
) -> None:
    runner = FakeRunner(staging_runner, reply=runner_that_opens_prs)
    open_pr_as_agent(core_link, runner, staging_alert)
    open_pr_as_agent(core_link, runner, later_high_load_alert(staging_alert, OTHER_DEAD_RUNBOOK))

    working_alert = later_high_load_alert(staging_alert, MAIN_URL)

    assert runbook_on_alert(client, staging_user, working_alert)["url"] == MAIN_URL
