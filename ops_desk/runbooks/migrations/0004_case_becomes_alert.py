"""Point runbook drafts and dead links at `alerts.Alert`; rename `case` to `alert` (ADR 0024).

The database keeps its rows: only the columns are renamed. The foreign keys already reference
the renamed `alerts_alert` table.
"""

from __future__ import annotations

import django.db.models.deletion
from django.db import migrations, models

RENAMES = """
ALTER TABLE runbooks_runbookdraft RENAME COLUMN case_id TO alert_id;
ALTER TABLE runbooks_deadrunbooklink RENAME COLUMN case_id TO alert_id;
"""

REVERSE_RENAMES = """
ALTER TABLE runbooks_deadrunbooklink RENAME COLUMN alert_id TO case_id;
ALTER TABLE runbooks_runbookdraft RENAME COLUMN alert_id TO case_id;
"""


def alert_field(related_name: str) -> models.ForeignKey:
    return models.ForeignKey(
        on_delete=django.db.models.deletion.PROTECT,
        related_name=related_name,
        to="alerts.alert",
    )


class Migration(migrations.Migration):
    dependencies = [
        ("runbooks", "0003_dead_runbook_links"),
        ("alerts", "0002_alert_and_event"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[migrations.RunSQL(RENAMES, REVERSE_RENAMES)],
            state_operations=[
                migrations.AlterField(
                    model_name="runbookdraft", name="case", field=alert_field("runbook_drafts")
                ),
                migrations.RenameField(
                    model_name="runbookdraft", old_name="case", new_name="alert"
                ),
                migrations.AlterField(
                    model_name="deadrunbooklink",
                    name="case",
                    field=alert_field("dead_runbook_links"),
                ),
                migrations.RenameField(
                    model_name="deadrunbooklink", old_name="case", new_name="alert"
                ),
            ],
        ),
    ]
