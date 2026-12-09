"""The alert-to-triage-to-topic path, end to end: the operator reads the triage on a phone."""

from __future__ import annotations

from collections.abc import Callable

from alerts.alertmanager_payloads import open_alert
from django.test import Client
from fake_messenger import FakeMessenger
from scripted_agent import ScriptedAgentRuntime


def test_an_alert_is_triaged_and_the_result_is_posted_in_its_topic(
    client: Client,
    messenger: FakeMessenger,
    agent_runtime: ScriptedAgentRuntime,
    run_jobs: Callable[[], None],
    staging_source_token: str,
) -> None:
    alert_id = open_alert(client, staging_source_token, severity="page")

    run_jobs()

    texts = [post.text for post in messenger.posts_to(messenger.topic_titled(f"#{alert_id} "))]
    [result] = [text for text in texts if text.startswith("Triage result")]
    assert "Recommendation: Rotate the logs on web-1" in result
    assert "Confidence: medium" in result
    assert "Runbook: https://forgejo.example/ops/runbooks/disk-full.md" in result
    assert "- promql `up` returned no series" in result
    assert texts[-1].startswith("State: triaging -> awaiting-human")
