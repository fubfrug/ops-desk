"""Move `cases.Case` and `cases.ReceivedAlert` here as `Alert` and `Event` (ADR 0024).

The tables are renamed, not copied, so every row keeps its ID and its contents. The state
side creates the models in this app. `cases` migration 0005 deletes them from the `cases`
state once every other app points at the new models.
"""

from __future__ import annotations

import django.db.models.deletion
from django.db import migrations, models

import ops_desk.clock

TABLE_RENAMES = """
ALTER TABLE cases_case RENAME TO alerts_alert;
ALTER TABLE alerts_alert RENAME COLUMN earlier_case_id TO earlier_alert_id;
ALTER TABLE alerts_alert RENAME CONSTRAINT case_state_is_known TO alert_state_is_known;
ALTER INDEX case_environment_time RENAME TO alert_environment_time;
ALTER TABLE cases_receivedalert RENAME TO alerts_event;
ALTER TABLE alerts_event RENAME COLUMN case_id TO alert_id;
ALTER TABLE alerts_event RENAME CONSTRAINT received_alert_identity_unique
    TO event_identity_unique;
"""

REVERSE_TABLE_RENAMES = """
ALTER TABLE alerts_event RENAME CONSTRAINT event_identity_unique
    TO received_alert_identity_unique;
ALTER TABLE alerts_event RENAME COLUMN alert_id TO case_id;
ALTER TABLE alerts_event RENAME TO cases_receivedalert;
ALTER INDEX alert_environment_time RENAME TO case_environment_time;
ALTER TABLE alerts_alert RENAME CONSTRAINT alert_state_is_known TO case_state_is_known;
ALTER TABLE alerts_alert RENAME COLUMN earlier_alert_id TO earlier_case_id;
ALTER TABLE alerts_alert RENAME TO cases_case;
"""

ALERT_STATES = ["open", "triaging", "awaiting-human", "remediating", "resolved", "closed"]

alert_model = migrations.CreateModel(
    name="Alert",
    fields=[
        (
            "id",
            models.BigAutoField(
                auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
            ),
        ),
        ("title", models.CharField(max_length=500)),
        (
            "state",
            models.CharField(
                choices=[
                    ("open", "Open"),
                    ("triaging", "Triaging"),
                    ("awaiting-human", "Awaiting Human"),
                    ("remediating", "Remediating"),
                    ("resolved", "Resolved"),
                    ("closed", "Closed"),
                ],
                default="open",
                max_length=20,
            ),
        ),
        ("severity", models.CharField(blank=True, max_length=50)),
        ("fingerprint", models.CharField(blank=True, db_index=True, max_length=64)),
        ("alert_name", models.CharField(blank=True, max_length=200)),
        ("host", models.CharField(blank=True, max_length=200)),
        ("service", models.CharField(blank=True, max_length=200)),
        ("opened_at", models.DateTimeField(default=ops_desk.clock.now)),
        ("firing_count", models.PositiveIntegerField(default=1)),
        ("resolved_at", models.DateTimeField(blank=True, null=True)),
        ("runbook_url", models.URLField(blank=True, max_length=1000)),
        (
            "earlier_alert",
            models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="later_alerts",
                to="alerts.alert",
            ),
        ),
        (
            "environment",
            models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="alerts",
                to="tenancy.environment",
            ),
        ),
    ],
    options={
        "ordering": ["-opened_at", "-id"],
        "indexes": [
            models.Index(fields=["environment", "-opened_at"], name="alert_environment_time")
        ],
        "constraints": [
            models.CheckConstraint(
                condition=models.Q(("state__in", ALERT_STATES)), name="alert_state_is_known"
            )
        ],
    },
)

event_model = migrations.CreateModel(
    name="Event",
    fields=[
        (
            "id",
            models.BigAutoField(
                auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
            ),
        ),
        ("source_alert_id", models.CharField(max_length=200)),
        ("starts_at", models.DateTimeField()),
        ("firing", models.BooleanField()),
        ("received_at", models.DateTimeField(default=ops_desk.clock.now)),
        (
            "alert",
            models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="alerts.alert",
            ),
        ),
        (
            "environment",
            models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="events",
                to="tenancy.environment",
            ),
        ),
    ],
    options={
        "constraints": [
            models.UniqueConstraint(
                fields=("environment", "source_alert_id", "starts_at", "firing"),
                name="event_identity_unique",
            )
        ],
    },
)


class Migration(migrations.Migration):
    # Every migration of release 0.1.0 that refers to the case tables runs first. A new install
    # then builds the old schema in full before this rename, as an upgraded install has it.
    dependencies = [
        ("alerts", "0001_initial"),
        ("cases", "0004_case_runbook_url"),
        ("tenancy", "0001_initial"),
        ("agents", "0002_session_guards"),
        ("evidence", "0003_command_line_actor"),
        ("runbooks", "0003_dead_runbook_links"),
        ("tickets", "0001_initial"),
        ("messaging", "0002_chat_connection"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[migrations.RunSQL(TABLE_RENAMES, REVERSE_TABLE_RENAMES)],
            state_operations=[alert_model, event_model],
        ),
    ]
