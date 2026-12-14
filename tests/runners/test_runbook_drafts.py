"""Draft runbook PRs at the core's HTTP seam: the agent opens one, the alert links it, and the
link moves to the main branch when the runner reports the merge.

An agent session calls `open_runbook_pr` on the alert's MCP endpoint with its bearer token. A
fake runner on an in-memory link answers the way the real runner does. See `mcp_scenarios`
for how each scenario shares the gateway's event loop and test transaction. Dead runbook
links are in `test_dead_runbook_links`.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth.models import User
from django.test import Client
from mcp_scenarios import FakeRunner, post_as, tool_call_request, tool_calls_on_alert
from runbook_draft_scenarios import (
    DRAFT_URL,
    MAIN_URL,
    OPEN_PR_ARGUMENTS,
    PR_URL,
    open_pr_as_agent,
    runbook_on_alert,
    runner_that_opens_prs,
)

from ops_desk.alerts.models import Alert
from ops_desk.runbooks import merge_watch
from runner.credentials import RunnerCredentials
from runner_protocol.messages import Refusal, ToolCall, ToolResult


def runner_whose_policy_refuses(call: ToolCall) -> Refusal:
    reason = "tool 'open_runbook_pr' is not allowed by the local policy"
    return Refusal(reason, correlation_id=call.correlation_id)


def runner_reporting(state: str, merged: bool) -> Callable[[ToolCall], ToolResult]:
    def reply(call: ToolCall) -> ToolResult:
        output = json.dumps({"state": state, "merged": merged})
        return ToolResult(output, correlation_id=call.correlation_id)

    return reply


def test_a_missing_runbook_gets_a_draft_pr_linked_on_the_alert(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    staging_user: User,
    staging_alert: Alert,
    client: Client,
) -> None:
    runner = FakeRunner(staging_runner, reply=runner_that_opens_prs)

    answer = open_pr_as_agent(core_link, runner, staging_alert)

    assert answer["result"]["isError"] is False
    [call] = runner.calls
    assert (call.tool, call.arguments) == ("open_runbook_pr", OPEN_PR_ARGUMENTS)
    assert runbook_on_alert(client, staging_user, staging_alert) == {
        "url": DRAFT_URL,
        "label": "draft, unreviewed",
        "pull_request_url": PR_URL,
    }
    page = client.get(f"/alerts/{staging_alert.pk}/").content.decode()
    assert DRAFT_URL in page
    assert "draft, unreviewed" in page


def test_a_policy_refusal_of_the_pr_tool_links_no_draft(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    staging_user: User,
    staging_alert: Alert,
    client: Client,
) -> None:
    runner = FakeRunner(staging_runner, reply=runner_whose_policy_refuses)

    answer = open_pr_as_agent(core_link, runner, staging_alert)

    assert answer["result"]["isError"] is True
    assert "not allowed by the local policy" in answer["result"]["content"][0]["text"]
    assert runbook_on_alert(client, staging_user, staging_alert) is None
    [logged] = tool_calls_on_alert(client, staging_user, staging_alert)
    assert (logged["tool"], logged["status"]) == ("open_runbook_pr", "refused")


def test_an_open_draft_stops_a_second_pr_for_the_same_alert(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    staging_alert: Alert,
) -> None:
    runner = FakeRunner(staging_runner, reply=runner_that_opens_prs)
    open_pr_as_agent(core_link, runner, staging_alert)
    second_alert = Alert.objects.create(
        environment=staging_alert.environment, title="HighLoad on web-2", alert_name="HighLoad"
    )

    answer = open_pr_as_agent(core_link, runner, second_alert)

    assert answer["result"]["isError"] is True
    assert DRAFT_URL in answer["result"]["content"][0]["text"]
    assert len(runner.calls) == 1


def watch_drafts(core_link: Callable, runner: FakeRunner, until: Callable[[], bool]) -> None:
    """Keep `runner` connected until `until()` holds, so the core's merge watch can poll it."""

    async def scenario() -> None:
        async with core_link() as link:
            serving = asyncio.create_task(runner.serve(link.runner_end))
            try:
                async with asyncio.timeout(5):
                    while not await asyncio.to_thread(until):
                        await asyncio.sleep(0.01)
            finally:
                serving.cancel()

    async_to_sync(scenario)()


@pytest.fixture
def fast_merge_watch(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(merge_watch, "RUNBOOK_POLL_SECONDS", 0.01)


@pytest.mark.usefixtures("fast_merge_watch")
@pytest.mark.django_db(transaction=True)
def test_the_link_moves_to_the_main_branch_when_the_pr_merges(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    staging_user: User,
    staging_alert: Alert,
) -> None:
    open_pr_as_agent(
        core_link, FakeRunner(staging_runner, reply=runner_that_opens_prs), staging_alert
    )
    merged_runner = FakeRunner(staging_runner, reply=runner_reporting("closed", merged=True))
    operator = Client()

    watch_drafts(
        core_link,
        merged_runner,
        until=lambda: runbook_on_alert(operator, staging_user, staging_alert)["label"] == "",
    )

    assert runbook_on_alert(operator, staging_user, staging_alert) == {
        "url": MAIN_URL,
        "label": "",
        "pull_request_url": PR_URL,
    }
    state_call = merged_runner.calls[0]
    assert state_call.tool == "forgejo_pr_state"
    assert state_call.arguments == {"repository": "floorwatch/infra", "number": 42}


@pytest.mark.usefixtures("fast_merge_watch")
@pytest.mark.django_db(transaction=True)
def test_the_draft_link_stays_while_the_pr_is_open(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    staging_user: User,
    staging_alert: Alert,
) -> None:
    open_pr_as_agent(
        core_link, FakeRunner(staging_runner, reply=runner_that_opens_prs), staging_alert
    )
    open_runner = FakeRunner(staging_runner, reply=runner_reporting("open", merged=False))

    watch_drafts(core_link, open_runner, until=lambda: len(open_runner.calls) >= 2)

    assert runbook_on_alert(Client(), staging_user, staging_alert)["label"] == "draft, unreviewed"


def test_a_logged_in_user_may_not_open_a_runbook_pr(
    staging_user: User, staging_alert: Alert
) -> None:
    body = tool_call_request("open_runbook_pr", **OPEN_PR_ARGUMENTS)

    answer = async_to_sync(post_as)(staging_user, f"/mcp/alerts/{staging_alert.pk}/", body).json()

    assert "may not call open_runbook_pr" in answer["error"]["message"]
