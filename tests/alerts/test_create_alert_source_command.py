"""The `create_alert_source` command prints a token once, and that token opens alerts."""

from __future__ import annotations

import io

import pytest
from alertmanager_payloads import alertmanager_alert, post_webhook, webhook_body
from django.core.management import CommandError, call_command
from django.test import Client

from ops_desk.audit.models import AuditEntry
from ops_desk.tenancy.models import Environment


def create_source(organization: str, environment: str) -> str:
    output = io.StringIO()
    call_command(
        "create_alert_source",
        "--organization",
        organization,
        "--environment",
        environment,
        "--name",
        "alertmanager",
        stdout=output,
    )
    return output.getvalue()


def token_from(printed: str) -> str:
    lines = printed.splitlines()
    return lines[lines.index("Store this bearer token now. It is not shown again:") + 1]


def test_printed_token_authenticates_the_webhook(client: Client, staging: Environment) -> None:
    printed = create_source("floor-watch", "staging")
    token = token_from(printed)

    response = post_webhook(client, webhook_body(alertmanager_alert()), token)

    assert response.status_code == 200


def test_next_step_names_the_webhook_url(staging: Environment) -> None:
    printed = create_source("floor-watch", "staging")

    assert printed.splitlines()[0].startswith("Created alert source ")
    assert printed.splitlines()[-1] == (
        "Next: point Alertmanager's webhook at https://ops.example.com/hooks/alertmanager/ "
        "with this token as its bearer token."
    )


def test_creation_is_audited_with_the_command_line_as_actor(staging: Environment) -> None:
    create_source("floor-watch", "staging")

    entry = AuditEntry.objects.get(action="alert_source.create")
    assert (entry.actor_type, entry.actor_id) == ("command_line", "create_alert_source")
    assert entry.payload == {"name": "alertmanager"}


def test_unknown_environment_is_an_error(staging: Environment) -> None:
    with pytest.raises(CommandError, match="No environment floor-watch/nowhere"):
        create_source("floor-watch", "nowhere")
