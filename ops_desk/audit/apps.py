"""Django app config for the audit log."""

from __future__ import annotations

from django.apps import AppConfig


class AuditConfig(AppConfig):
    """Registers the audit models under the `audit` app label."""

    name = "ops_desk.audit"
    label = "audit"
