"""The per-case budget at the HTTP seam: a session that goes over it stops, and a person takes over.

Issue #1 (confirmed): an overrun stops the session, records what the agent found so far with
"budget exceeded", and moves the case to `awaiting-human`.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta

import pytest
from case_reads import case_as_operator, items_of_kind
from cases.alertmanager_payloads import open_case
from django.contrib.auth.models import User
from django.test import Client
from fake_clock import FakeClock
from scripted_agent import AgentContext, ScriptedAgentRuntime

pytestmark = pytest.mark.usefixtures("empty_job_queue")

PARTIAL_FINDINGS = {"findings": "The disk on web-1 is 97% full so far."}


def query_then_keep_going(agent: AgentContext) -> dict[str, object]:
    agent.call("tools/call", {"name": "promql", "arguments": {"query": "up"}})
    agent.keeps_running = True
    return PARTIAL_FINDINGS


def test_a_session_over_its_token_budget_stops_and_hands_the_case_to_a_person(
    client: Client,
    staging_source_token: str,
    staging_user: User,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    def spend_too_many_tokens(agent: AgentContext) -> dict[str, object]:
        agent.tokens_used = 200_001  # The default `case_token_budget` is 200,000.
        return query_then_keep_going(agent)

    agent_runtime.script = spend_too_many_tokens
    case_id = open_case(client, staging_source_token)

    run_jobs()

    case = case_as_operator(client, staging_user, case_id)
    assert case["state"] == "awaiting-human"
    [result_item] = items_of_kind(case, "triage_result")
    assert result_item["result"]["problem"].startswith("budget exceeded")
    assert result_item["result"]["findings"] == PARTIAL_FINDINGS["findings"]
    [session] = case["agent_sessions"]
    assert session["state"] == "stopped"
    assert session["tokens_used"] == 200_001
    assert agent_runtime.sessions[0].stopped
    assert [item["tool"] for item in items_of_kind(case, "tool_call")] == ["promql"]


def test_a_session_over_its_time_budget_stops_and_hands_the_case_to_a_person(
    client: Client,
    clock: FakeClock,
    staging_source_token: str,
    staging_user: User,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    def run_too_long(agent: AgentContext) -> dict[str, object]:
        partial = query_then_keep_going(agent)
        clock.advance(timedelta(minutes=16))  # The default `case_time_budget_minutes` is 15.
        return partial

    agent_runtime.script = run_too_long
    case_id = open_case(client, staging_source_token)

    run_jobs()

    case = case_as_operator(client, staging_user, case_id)
    assert case["state"] == "awaiting-human"
    [result_item] = items_of_kind(case, "triage_result")
    assert "budget exceeded" in result_item["result"]["problem"]
    assert "minutes" in result_item["result"]["problem"]
    assert case["agent_sessions"][0]["state"] == "stopped"


def test_a_session_inside_its_budget_is_not_stopped(
    client: Client,
    staging_source_token: str,
    staging_user: User,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
) -> None:
    case_id = open_case(client, staging_source_token)

    run_jobs()

    case = case_as_operator(client, staging_user, case_id)
    assert not agent_runtime.sessions[0].stopped
    assert case["agent_sessions"][0]["state"] == "finished"
    assert "problem" not in items_of_kind(case, "triage_result")[0]["result"]
