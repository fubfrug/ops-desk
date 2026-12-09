"""Move stored values of the three `case` settings to their `alert` keys (ADR 0024).

The values do not change. Audit entries that recorded a change to an old key keep that key,
because the audit log is never rewritten.
"""

from __future__ import annotations

from django.apps.registry import Apps
from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor

# A copy of `RENAMED_KEYS` in `ops_desk.settings_store.registry` as it was when this migration
# was written. A migration must not change when the code it once imported changes.
RENAMED_KEYS = {
    "case_token_budget": "alert_token_budget",
    "case_time_budget_minutes": "alert_time_budget_minutes",
    "storm_case_threshold": "storm_alert_threshold",
}


def rename_keys(apps: Apps, renames: dict[str, str]) -> None:
    setting_value = apps.get_model("settings_store", "SettingValue")
    for old_key, new_key in renames.items():
        setting_value.objects.filter(key=old_key).update(key=new_key)


def forward(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    rename_keys(apps, RENAMED_KEYS)


def backward(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    rename_keys(apps, {new_key: old_key for old_key, new_key in RENAMED_KEYS.items()})


class Migration(migrations.Migration):
    dependencies = [
        ("settings_store", "0002_remove_max_concurrent_agent_sessions"),
    ]

    operations = [
        migrations.RunPython(forward, backward),
    ]
