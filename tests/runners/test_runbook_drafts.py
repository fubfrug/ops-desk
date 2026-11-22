"""Draft runbook PRs at the core's HTTP seam: the agent opens one, the case links it, and the
link moves to the main branch when the runner reports the merge.

An agent session calls `open_runbook_pr` on the case's MCP endpoint with its bearer token. A
fake runner on an in-memory link answers the way the real runner does. See `mcp_scenarios`
for how each scenario shares the gateway's event loop and test transaction.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from datetime import timedelta

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth.models import User
from django.test import AsyncClient, Client
from mcp_scenarios import FakeRunner, post_as, tool_call_request, tool_calls_on_case

from ops_desk import clock
from ops_desk.agents.models import TRIAGE_SCOPES, AgentSession
from ops_desk.cases.models import Case
from ops_desk.runbooks import merge_watch
from runner.credentials import RunnerCredentials
from runner_protocol.messages import Refusal, ToolCall, ToolResult

FORGEJO = "https://git.floorwatch.test/floorwatch/infra"
DRAFT_URL = f"{FORGEJO}/src/branch/ops-desk/runbook-high-load-1a2b3c/runbooks/high-load.md"
MAIN_URL = f"{FORGEJO}/src/branch/main/runbooks/high-load.md"
PR_URL = f"{FORGEJO}/pulls/42"
OPENED = {
    "repository": "floorwatch/infra",
    "path": "runbooks/high-load.md",
    "number": 42,
    "pull_request_url": PR_URL,
    "branch": "ops-desk/runbook-high-load-1a2b3c",
    "base": "main",
    "draft_url": DRAFT_URL,
    "main_url": MAIN_URL,
}
OPEN_PR_ARGUMENTS = {
    "repository": "floorwatch/infra",
    "path": "runbooks/high-load.md",
    "title": "Runbook for HighLoad",
    "content": "# HighLoad\n\n1. Check `uptime`.\n",
}


def runner_that_opens_prs(call: ToolCall) -> ToolResult:
    return ToolResult(json.dumps(OPENED), correlation_id=call.correlation_id)


def runner_whose_policy_refuses(call: ToolCall) -> Refusal:
    reason = "tool 'open_runbook_pr' is not allowed by the local policy"
    return Refusal(reason, correlation_id=call.correlation_id)


def runner_reporting(state: str, merged: bool) -> Callable[[ToolCall], ToolResult]:
    def reply(call: ToolCall) -> ToolResult:
        output = json.dumps({"state": state, "merged": merged})
        return ToolResult(output, correlation_id=call.correlation_id)

    return reply


def session_token(case: Case) -> str:
    expires_at = clock.now() + timedelta(minutes=15)
    _session, token = AgentSession.start(
        case=case, scopes=TRIAGE_SCOPES, model="sonnet", expires_at=expires_at
    )
    return token


def open_pr_as_agent(core_link: Callable, runner: FakeRunner, case: Case) -> dict[str, object]:
    """Connect `runner`, then call `open_runbook_pr` on the case as its agent session."""
    token = session_token(case)
    body = tool_call_request("open_runbook_pr", **OPEN_PR_ARGUMENTS)

    async def scenario() -> dict[str, object]:
        async with core_link() as link:
            serving = asyncio.create_task(runner.serve(link.runner_end))
            try:
                await asyncio.wait_for(runner.connected.wait(), timeout=5)
                response = await AsyncClient().post(
                    f"/mcp/cases/{case.pk}/",
                    body,
                    content_type="application/json",
                    headers={"Authorization": f"Bearer {token}"},
                )
                return response.json()
            finally:
                serving.cancel()

    return async_to_sync(scenario)()


def runbook_on_case(client: Client, user: User, case: Case) -> object:
    client.force_login(user)
    return client.get(f"/api/cases/{case.pk}/").json()["runbook"]


def test_a_missing_runbook_gets_a_draft_pr_linked_on_the_case(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    staging_user: User,
    staging_case: Case,
    client: Client,
) -> None:
    runner = FakeRunner(staging_runner, reply=runner_that_opens_prs)

    answer = open_pr_as_agent(core_link, runner, staging_case)

    assert answer["result"]["isError"] is False
    [call] = runner.calls
    assert (call.tool, call.arguments) == ("open_runbook_pr", OPEN_PR_ARGUMENTS)
    assert runbook_on_case(client, staging_user, staging_case) == {
        "url": DRAFT_URL,
        "label": "draft, unreviewed",
        "pull_request_url": PR_URL,
    }
    page = client.get(f"/cases/{staging_case.pk}/").content.decode()
    assert DRAFT_URL in page
    assert "draft, unreviewed" in page


def test_a_policy_refusal_of_the_pr_tool_links_no_draft(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    staging_user: User,
    staging_case: Case,
    client: Client,
) -> None:
    runner = FakeRunner(staging_runner, reply=runner_whose_policy_refuses)

    answer = open_pr_as_agent(core_link, runner, staging_case)

    assert answer["result"]["isError"] is True
    assert "not allowed by the local policy" in answer["result"]["content"][0]["text"]
    assert runbook_on_case(client, staging_user, staging_case) is None
    [logged] = tool_calls_on_case(client, staging_user, staging_case)
    assert (logged["tool"], logged["status"]) == ("open_runbook_pr", "refused")


def test_an_open_draft_stops_a_second_pr_for_the_same_alert(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    staging_case: Case,
) -> None:
    runner = FakeRunner(staging_runner, reply=runner_that_opens_prs)
    open_pr_as_agent(core_link, runner, staging_case)
    second_case = Case.objects.create(
        environment=staging_case.environment, title="HighLoad on web-2", alert_name="HighLoad"
    )

    answer = open_pr_as_agent(core_link, runner, second_case)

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
    staging_case: Case,
) -> None:
    open_pr_as_agent(
        core_link, FakeRunner(staging_runner, reply=runner_that_opens_prs), staging_case
    )
    merged_runner = FakeRunner(staging_runner, reply=runner_reporting("closed", merged=True))
    operator = Client()

    watch_drafts(
        core_link,
        merged_runner,
        until=lambda: runbook_on_case(operator, staging_user, staging_case)["label"] == "",
    )

    assert runbook_on_case(operator, staging_user, staging_case) == {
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
    staging_case: Case,
) -> None:
    open_pr_as_agent(
        core_link, FakeRunner(staging_runner, reply=runner_that_opens_prs), staging_case
    )
    open_runner = FakeRunner(staging_runner, reply=runner_reporting("open", merged=False))

    watch_drafts(core_link, open_runner, until=lambda: len(open_runner.calls) >= 2)

    assert runbook_on_case(Client(), staging_user, staging_case)["label"] == "draft, unreviewed"


def test_a_logged_in_user_may_not_open_a_runbook_pr(staging_user: User, staging_case: Case) -> None:
    body = tool_call_request("open_runbook_pr", **OPEN_PR_ARGUMENTS)

    answer = async_to_sync(post_as)(staging_user, f"/mcp/cases/{staging_case.pk}/", body).json()

    assert "may not call open_runbook_pr" in answer["error"]["message"]


DEAD_RUNBOOK = f"{FORGEJO}/src/branch/main/runbooks/deleted.md"


def annotate(case: Case, runbook_url: str) -> Case:
    case.runbook_url = runbook_url
    case.save(update_fields=["runbook_url"])
    return case


def test_a_draft_replaces_a_dead_runbook_link_on_the_case(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    staging_user: User,
    staging_case: Case,
    client: Client,
) -> None:
    annotate(staging_case, DEAD_RUNBOOK)
    runner = FakeRunner(staging_runner, reply=runner_that_opens_prs)

    answer = open_pr_as_agent(core_link, runner, staging_case)

    assert answer["result"]["isError"] is False
    assert runbook_on_case(client, staging_user, staging_case) == {
        "url": DRAFT_URL,
        "label": "draft, unreviewed",
        "pull_request_url": PR_URL,
    }
    entries = client.get("/api/audit/").json()["entries"]
    [opened] = [entry for entry in entries if entry["action"] == "case.runbook_draft_opened"]
    assert opened["payload"]["replaces_url"] == DEAD_RUNBOOK


def test_a_later_case_with_the_same_dead_link_shows_the_draft(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    staging_user: User,
    staging_case: Case,
    client: Client,
) -> None:
    annotate(staging_case, DEAD_RUNBOOK)
    runner = FakeRunner(staging_runner, reply=runner_that_opens_prs)
    open_pr_as_agent(core_link, runner, staging_case)
    later_case = Case.objects.create(
        environment=staging_case.environment, title="HighLoad on web-2", alert_name="HighLoad"
    )
    annotate(later_case, DEAD_RUNBOOK)

    assert runbook_on_case(client, staging_user, later_case)["url"] == DRAFT_URL


def test_a_working_runbook_link_still_wins_over_a_draft_that_replaced_another(
    core_link: Callable,
    staging_runner: RunnerCredentials,
    staging_user: User,
    staging_case: Case,
    client: Client,
) -> None:
    annotate(staging_case, DEAD_RUNBOOK)
    runner = FakeRunner(staging_runner, reply=runner_that_opens_prs)
    open_pr_as_agent(core_link, runner, staging_case)
    later_case = Case.objects.create(
        environment=staging_case.environment, title="HighLoad on web-3", alert_name="HighLoad"
    )
    annotate(later_case, MAIN_URL)

    assert runbook_on_case(client, staging_user, later_case)["url"] == MAIN_URL
