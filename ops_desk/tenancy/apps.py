"""Django app config for tenancy."""

from __future__ import annotations

from django.apps import AppConfig


class TenancyConfig(AppConfig):
    """Registers the tenancy models under the `tenancy` app label."""

    name = "ops_desk.tenancy"
    label = "tenancy"
