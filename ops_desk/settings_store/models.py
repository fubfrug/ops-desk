"""The stored setting value: one row per environment and key that someone has set.

A key with no row reads as its registry default. Read and write rows only through
`ops_desk.settings_store.store`, which applies pins and writes the audit entry.
"""

from __future__ import annotations

from django.db import models

from ops_desk.tenancy.models import Environment


class SettingValue(models.Model):
    """The value one environment uses for one setting key, as the operator last set it."""

    environment = models.ForeignKey(
        Environment, on_delete=models.CASCADE, related_name="setting_values"
    )
    key = models.CharField(max_length=100)
    value = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["environment", "key"], name="one_setting_value_per_environment_and_key"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.environment}: {self.key} = {self.value!r}"
