"""Point tickets and comments at `alerts.Alert` and rename `case` to `alert` (ADR 0024).

The database keeps its rows: only the columns and the comment index are renamed. The
foreign keys already reference the renamed `alerts_alert` table.
"""

from __future__ import annotations

import django.db.models.deletion
from django.db import migrations, models

RENAMES = """
ALTER TABLE tickets_ticket RENAME COLUMN case_id TO alert_id;
ALTER TABLE tickets_comment RENAME COLUMN case_id TO alert_id;
ALTER INDEX ticket_comment_case_time RENAME TO ticket_comment_alert_time;
"""

REVERSE_RENAMES = """
ALTER INDEX ticket_comment_alert_time RENAME TO ticket_comment_case_time;
ALTER TABLE tickets_comment RENAME COLUMN alert_id TO case_id;
ALTER TABLE tickets_ticket RENAME COLUMN alert_id TO case_id;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("tickets", "0001_initial"),
        ("alerts", "0002_alert_and_event"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[migrations.RunSQL(RENAMES, REVERSE_RENAMES)],
            state_operations=[
                migrations.RemoveIndex(model_name="comment", name="ticket_comment_case_time"),
                migrations.AlterField(
                    model_name="ticket",
                    name="case",
                    field=models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="alerts.alert",
                    ),
                ),
                migrations.RenameField(model_name="ticket", old_name="case", new_name="alert"),
                migrations.AlterField(
                    model_name="comment",
                    name="case",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="alerts.alert",
                    ),
                ),
                migrations.RenameField(model_name="comment", old_name="case", new_name="alert"),
                migrations.AddIndex(
                    model_name="comment",
                    index=models.Index(fields=["alert", "at"], name="ticket_comment_alert_time"),
                ),
            ],
        ),
    ]
