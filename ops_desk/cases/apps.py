"""Django app config for the `cases` migration history."""

from __future__ import annotations

from django.apps import AppConfig


class CasesConfig(AppConfig):
    """Keeps the `cases` app label, so its migrations still load. It defines no models."""

    name = "ops_desk.cases"
    label = "cases"
