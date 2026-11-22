"""Django app config for alert sources."""

from __future__ import annotations

from django.apps import AppConfig


class AlertsConfig(AppConfig):
    """Registers the alert source models under the `alerts` app label."""

    name = "ops_desk.alerts"
    label = "alerts"
