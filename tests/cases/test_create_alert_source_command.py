"""The `create_alert_source` command prints a token once, and that token opens cases."""

from __future__ import annotations

import io

import pytest
from alertmanager_payloads import alert, post_webhook, webhook_body
from django.core.management import CommandError, call_command
from django.test import Client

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


def test_printed_token_authenticates_the_webhook(client: Client, staging: Environment) -> None:
    printed = create_source("floor-watch", "staging")
    token = printed.strip().splitlines()[-1]

    response = post_webhook(client, webhook_body(alert()), token)

    assert response.status_code == 200


def test_unknown_environment_is_an_error(staging: Environment) -> None:
    with pytest.raises(CommandError):
        create_source("floor-watch", "nowhere")
