"""Rename `CaseTopic` to `AlertTopic` and point it at `alerts.Alert` (ADR 0024).

The database keeps its rows: the table, its column, and its constraint are renamed. Existing
Telegram topics keep their conversation, so they keep working.
"""

from __future__ import annotations

import django.db.models.deletion
from django.db import migrations, models

RENAMES = """
ALTER TABLE messaging_casetopic RENAME TO messaging_alerttopic;
ALTER TABLE messaging_alerttopic RENAME COLUMN case_id TO alert_id;
ALTER TABLE messaging_alerttopic RENAME CONSTRAINT case_topic_conversation_unique
    TO alert_topic_conversation_unique;
"""

REVERSE_RENAMES = """
ALTER TABLE messaging_alerttopic RENAME CONSTRAINT alert_topic_conversation_unique
    TO case_topic_conversation_unique;
ALTER TABLE messaging_alerttopic RENAME COLUMN alert_id TO case_id;
ALTER TABLE messaging_alerttopic RENAME TO messaging_casetopic;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("messaging", "0002_chat_connection"),
        ("alerts", "0002_alert_and_event"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[migrations.RunSQL(RENAMES, REVERSE_RENAMES)],
            state_operations=[
                migrations.RemoveConstraint(
                    model_name="casetopic", name="case_topic_conversation_unique"
                ),
                migrations.RenameModel(old_name="CaseTopic", new_name="AlertTopic"),
                migrations.AlterField(
                    model_name="alerttopic",
                    name="case",
                    field=models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="topic",
                        to="alerts.alert",
                    ),
                ),
                migrations.RenameField(model_name="alerttopic", old_name="case", new_name="alert"),
                migrations.AddConstraint(
                    model_name="alerttopic",
                    constraint=models.UniqueConstraint(
                        fields=("provider", "conversation"), name="alert_topic_conversation_unique"
                    ),
                ),
            ],
        ),
    ]
