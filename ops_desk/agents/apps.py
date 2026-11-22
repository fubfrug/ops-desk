"""Django app config for agent sessions and triage."""

from __future__ import annotations

from django.apps import AppConfig


class AgentsConfig(AppConfig):
    """Registers agent sessions under the `agents` app label."""

    name = "ops_desk.agents"
    label = "agents"
