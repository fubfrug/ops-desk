"""Delete stored values of `max_concurrent_agent_sessions`, which is no longer a setting.

The concurrency limit is the deployment-wide `MAX_CONCURRENT_AGENT_SESSIONS` now (ADR 0021),
so a per-environment value would only sit in the table unread.
"""

from __future__ import annotations

from django.apps.registry import Apps
from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor

REMOVED_KEY = "max_concurrent_agent_sessions"


def delete_removed_setting(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    setting_value = apps.get_model("settings_store", "SettingValue")
    setting_value.objects.filter(key=REMOVED_KEY).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("settings_store", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(delete_removed_setting, migrations.RunPython.noop),
    ]
