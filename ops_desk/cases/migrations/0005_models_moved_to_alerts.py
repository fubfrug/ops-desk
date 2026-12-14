"""Drop `Case` and `ReceivedAlert` from this app's state. Their tables now belong to `alerts`.

`alerts` migration 0002 renamed the tables and took the models over, so this migration
changes nothing in the database (ADR 0024).
"""

from __future__ import annotations

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("cases", "0004_case_runbook_url"),
        ("alerts", "0002_alert_and_event"),
        ("agents", "0003_case_becomes_alert"),
        ("evidence", "0004_case_becomes_alert"),
        ("runbooks", "0004_case_becomes_alert"),
        ("tickets", "0002_case_becomes_alert"),
        ("messaging", "0003_case_topic_becomes_alert_topic"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[],
            state_operations=[
                migrations.DeleteModel(name="ReceivedAlert"),
                migrations.DeleteModel(name="Case"),
            ],
        ),
    ]
