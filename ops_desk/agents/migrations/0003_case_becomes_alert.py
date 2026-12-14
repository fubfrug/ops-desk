"""Point agent sessions at `alerts.Alert` and rename their `case` fields to `alert` (ADR 0024).

The database keeps its rows: only the column and the join table are renamed. The foreign
keys already reference the renamed `alerts_alert` table.
"""

from __future__ import annotations

import django.db.models.deletion
from django.db import migrations, models

RENAMES = """
ALTER TABLE agents_agentsession RENAME COLUMN case_id TO alert_id;
ALTER TABLE agents_agentsession_covered_cases RENAME TO agents_agentsession_covered_alerts;
ALTER TABLE agents_agentsession_covered_alerts RENAME COLUMN case_id TO alert_id;
"""

REVERSE_RENAMES = """
ALTER TABLE agents_agentsession_covered_alerts RENAME COLUMN alert_id TO case_id;
ALTER TABLE agents_agentsession_covered_alerts RENAME TO agents_agentsession_covered_cases;
ALTER TABLE agents_agentsession RENAME COLUMN alert_id TO case_id;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("agents", "0002_session_guards"),
        ("alerts", "0002_alert_and_event"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[migrations.RunSQL(RENAMES, REVERSE_RENAMES)],
            state_operations=[
                migrations.AlterField(
                    model_name="agentsession",
                    name="case",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="agent_sessions",
                        to="alerts.alert",
                    ),
                ),
                migrations.RenameField(
                    model_name="agentsession", old_name="case", new_name="alert"
                ),
                migrations.AlterField(
                    model_name="agentsession",
                    name="covered_cases",
                    field=models.ManyToManyField(
                        related_name="covering_sessions", to="alerts.alert"
                    ),
                ),
                migrations.RenameField(
                    model_name="agentsession", old_name="covered_cases", new_name="covered_alerts"
                ),
            ],
        ),
    ]
