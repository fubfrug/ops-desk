"""Django app config for draft runbooks."""

from __future__ import annotations

from django.apps import AppConfig


class RunbooksConfig(AppConfig):
    """Registers the draft runbook records under the `runbooks` app label."""

    name = "ops_desk.runbooks"
    label = "runbooks"
