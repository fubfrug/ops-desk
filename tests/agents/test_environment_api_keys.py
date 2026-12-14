"""Each environment's triage runs with that environment's own Anthropic API key (story 55).

The key comes from `ANTHROPIC_API_KEY_<ORGANIZATION>__<ENVIRONMENT>`. The core passes it to
the agent runtime with the session request, and never logs it or stores it. Two environments
whose slugs map to the same variable get no key: their triage fails and says why (ADR 0022).
"""

from __future__ import annotations

import logging
from collections.abc import Callable

import pytest
from alert_reads import alert_as_operator, items_of_kind
from alerts.alertmanager_payloads import open_alert
from django.contrib.auth.models import User
from django.test import Client
from scripted_agent import ScriptedAgentRuntime

from ops_desk.agents.models import AgentSession
from ops_desk.alerts.models import AlertSource
from ops_desk.tenancy.models import Environment, EnvironmentRole, Organization, Role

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
    monkeypatch.setenv("ANTHROPIC_API_KEY_FLOOR_WATCH__STAGING", STAGING_KEY)
    monkeypatch.setenv("ANTHROPIC_API_KEY_FLOOR_WATCH__PRODUCTION", PRODUCTION_KEY)
    _source, production_token = AlertSource.issue(environment=production, name="prod am")
    staging_alert = open_alert(client, staging_source_token)
    production_alert = open_alert(client, production_token, host="db-1")
    caplog.set_level(logging.DEBUG)

    run_jobs()

    keys_by_alert = {
        int(request.mcp_url.rstrip("/").rsplit("/", 1)[1]): request.api_key
        for request in agent_runtime.requests
    }
    assert keys_by_alert == {staging_alert: STAGING_KEY, production_alert: PRODUCTION_KEY}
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
    monkeypatch.setenv("ANTHROPIC_API_KEY_FLOOR_WATCH__PRODUCTION", PRODUCTION_KEY)
    monkeypatch.delenv("ANTHROPIC_API_KEY_FLOOR_WATCH__STAGING", raising=False)
    open_alert(client, staging_source_token)

    run_jobs()

    [request] = agent_runtime.requests
    assert request.api_key == ""


def operator_of(environment: Environment) -> User:
    user = User.objects.create_user(username=f"operator-{environment.pk}", password="pass")
    EnvironmentRole.objects.create(user=user, environment=environment, role=Role.OPERATOR)
    return user


def keys_by_alert(agent_runtime: ScriptedAgentRuntime) -> dict[int, str]:
    return {
        int(request.mcp_url.rstrip("/").rsplit("/", 1)[1]): request.api_key
        for request in agent_runtime.requests
    }


def test_two_environments_that_share_a_variable_get_no_key(
    client: Client,
    organization: Organization,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`floor-watch` and `floor_watch` both map to one variable, so neither may use it."""
    dashed = Environment.objects.create(
        organization=organization, name="Floor watch", slug="floor-watch"
    )
    underscored = Environment.objects.create(
        organization=organization, name="Floor watch 2", slug="floor_watch"
    )
    monkeypatch.setenv("ANTHROPIC_API_KEY_FLOOR_WATCH__FLOOR_WATCH", STAGING_KEY)
    _source, token = AlertSource.issue(environment=underscored, name="floor am")
    alert_id = open_alert(client, token)

    run_jobs()

    assert STAGING_KEY not in keys_by_alert(agent_runtime).values()
    alert = alert_as_operator(client, operator_of(underscored), alert_id)
    assert alert["agent_sessions"][0]["state"] == "failed"
    [result_item] = items_of_kind(alert, "triage_result")
    problem = result_item["result"]["problem"]
    assert "ANTHROPIC_API_KEY_FLOOR_WATCH__FLOOR_WATCH" in problem
    assert str(dashed) in problem
    assert STAGING_KEY not in problem


def test_the_same_slug_in_two_organizations_gets_two_keys(
    client: Client,
    staging: Environment,
    staging_source_token: str,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    other_organization = Organization.objects.create(name="Acme", slug="acme")
    other_staging = Environment.objects.create(
        organization=other_organization, name="Staging", slug="staging"
    )
    monkeypatch.setenv("ANTHROPIC_API_KEY_FLOOR_WATCH__STAGING", STAGING_KEY)
    monkeypatch.setenv("ANTHROPIC_API_KEY_ACME__STAGING", PRODUCTION_KEY)
    _source, other_token = AlertSource.issue(environment=other_staging, name="acme am")
    floor_watch_alert = open_alert(client, staging_source_token)
    acme_alert = open_alert(client, other_token, host="db-1")

    run_jobs()

    assert keys_by_alert(agent_runtime) == {
        floor_watch_alert: STAGING_KEY,
        acme_alert: PRODUCTION_KEY,
    }
