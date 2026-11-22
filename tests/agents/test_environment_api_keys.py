"""Each environment's triage runs with that environment's own Anthropic API key (story 55).

The key comes from `ANTHROPIC_API_KEY_<SLUG>`. The core passes it to the agent runtime with
the session request, and never logs it or stores it.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

import pytest
from cases.alertmanager_payloads import open_case
from django.test import Client
from scripted_agent import ScriptedAgentRuntime

from ops_desk.agents.models import AgentSession
from ops_desk.alerts.models import AlertSource
from ops_desk.tenancy.models import Environment

pytestmark = pytest.mark.usefixtures("empty_job_queue")

STAGING_KEY = "sk-staging-key-for-tests"
PRODUCTION_KEY = "sk-production-key-for-tests"


def test_each_environment_triage_gets_only_its_own_api_key(
    client: Client,
    staging_source_token: str,
    production: Environment,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY_STAGING", STAGING_KEY)
    monkeypatch.setenv("ANTHROPIC_API_KEY_PRODUCTION", PRODUCTION_KEY)
    _source, production_token = AlertSource.issue(environment=production, name="prod am")
    staging_case = open_case(client, staging_source_token)
    production_case = open_case(client, production_token, host="db-1")
    caplog.set_level(logging.DEBUG)

    run_jobs()

    keys_by_case = {
        int(request.mcp_url.rstrip("/").rsplit("/", 1)[1]): request.api_key
        for request in agent_runtime.requests
    }
    assert keys_by_case == {staging_case: STAGING_KEY, production_case: PRODUCTION_KEY}
    assert STAGING_KEY not in caplog.text
    assert PRODUCTION_KEY not in caplog.text
    for session in AgentSession.objects.all():
        assert STAGING_KEY not in str(session.__dict__)
        assert PRODUCTION_KEY not in str(session.__dict__)


def test_an_environment_without_a_key_gets_an_empty_key(
    client: Client,
    staging_source_token: str,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The real runtime refuses an empty key; see `test_claude_code_adapter`."""
    monkeypatch.setenv("ANTHROPIC_API_KEY_PRODUCTION", PRODUCTION_KEY)
    monkeypatch.delenv("ANTHROPIC_API_KEY_STAGING", raising=False)
    open_case(client, staging_source_token)

    run_jobs()

    [request] = agent_runtime.requests
    assert request.api_key == ""
