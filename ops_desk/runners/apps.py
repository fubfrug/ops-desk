"""Django app config for runners."""

from __future__ import annotations

from django.apps import AppConfig


class RunnersConfig(AppConfig):
    """Registers the runner models under the `runners` app label."""

    name = "ops_desk.runners"
    label = "runners"
