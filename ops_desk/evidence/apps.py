"""Django app config for evidence tools."""

from __future__ import annotations

from django.apps import AppConfig


class EvidenceConfig(AppConfig):
    """Registers the tool call records under the `evidence` app label."""

    name = "ops_desk.evidence"
    label = "evidence"
