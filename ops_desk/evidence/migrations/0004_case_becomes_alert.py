"""Point tool call records at `alerts.Alert` and rename `case` to `alert` (ADR 0024).

The database keeps its rows: only the column is renamed. The foreign key already references
the renamed `alerts_alert` table.
"""

from __future__ import annotations

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("evidence", "0003_command_line_actor"),
        ("alerts", "0002_alert_and_event"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunSQL(
                    "ALTER TABLE evidence_toolcallrecord RENAME COLUMN case_id TO alert_id;",
                    "ALTER TABLE evidence_toolcallrecord RENAME COLUMN alert_id TO case_id;",
                ),
            ],
            state_operations=[
                migrations.AlterField(
                    model_name="toolcallrecord",
                    name="case",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="tool_calls",
                        to="alerts.alert",
                    ),
                ),
                migrations.RenameField(
                    model_name="toolcallrecord", old_name="case", new_name="alert"
                ),
            ],
        ),
    ]
