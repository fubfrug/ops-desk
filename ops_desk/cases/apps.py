"""Django app config for cases."""

from __future__ import annotations

from django.apps import AppConfig


class CasesConfig(AppConfig):
    """Registers the case models under the `cases` app label."""

    name = "ops_desk.cases"
    label = "cases"
