"""Rename the indexes, constraints, and sequences whose names still say `case` (ADR 0024).

Postgres keeps an object's name when its table or column is renamed, so after the earlier
migrations names such as `tickets_comment_case_id_6c66f495` remain. Django finds these
objects by their columns, not their names, so the new names change no behavior. They keep
the database readable.

The names Django tracks in its state (`alert_state_is_known` and the like) were renamed by
the migrations that changed that state. Reversing this migration keeps the new names.
"""

from __future__ import annotations

from django.apps.registry import Apps
from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor

# Postgres cuts identifiers at 63 bytes.
MAX_NAME_LENGTH = 63

# Applied in order, so the longer table names change before the bare word.
NAME_PARTS = [
    ("cases_receivedalert", "alerts_event"),
    ("cases_case", "alerts_alert"),
    ("covered_cases", "covered_alerts"),
    ("casetopic", "alerttopic"),
    ("case", "alert"),
]

TABLES = [
    "alerts_alert",
    "alerts_event",
    "agents_agentsession",
    "agents_agentsession_covered_alerts",
    "evidence_toolcallrecord",
    "runbooks_runbookdraft",
    "runbooks_deadrunbooklink",
    "tickets_ticket",
    "tickets_comment",
    "messaging_alerttopic",
]

CONSTRAINTS = """
SELECT conrelid::regclass::text, conname FROM pg_constraint
WHERE conrelid = ANY(%s::regclass[]) AND conname LIKE '%%case%%'
"""

INDEXES = """
SELECT indexname FROM pg_indexes
WHERE schemaname = current_schema() AND tablename = ANY(%s) AND indexname LIKE '%%case%%'
"""

# Only sequences that a column of these tables owns: serial (`a`) or identity (`i`).
SEQUENCES = """
SELECT DISTINCT sequence.relname FROM pg_class AS sequence
JOIN pg_depend AS dependency
    ON dependency.objid = sequence.oid AND dependency.deptype IN ('a', 'i')
WHERE sequence.relkind = 'S' AND dependency.refobjid = ANY(%s::regclass[])
    AND sequence.relname LIKE '%%case%%'
"""


def new_name(name: str) -> str:
    for old, new in NAME_PARTS:
        name = name.replace(old, new)
    return name[:MAX_NAME_LENGTH]


def rename_database_names(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    """Rename constraints first: renaming a unique or primary key constraint renames its index."""
    if schema_editor.connection.vendor != "postgresql":
        return
    quote = schema_editor.quote_name
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(CONSTRAINTS, [TABLES])
        for table, name in cursor.fetchall():
            schema_editor.execute(
                f"ALTER TABLE {quote(table)} RENAME CONSTRAINT {quote(name)}"
                f" TO {quote(new_name(name))}"
            )
        cursor.execute(INDEXES, [TABLES])
        for (name,) in cursor.fetchall():
            schema_editor.execute(f"ALTER INDEX {quote(name)} RENAME TO {quote(new_name(name))}")
        cursor.execute(SEQUENCES, [TABLES])
        for (name,) in cursor.fetchall():
            schema_editor.execute(f"ALTER SEQUENCE {quote(name)} RENAME TO {quote(new_name(name))}")


class Migration(migrations.Migration):
    dependencies = [
        ("alerts", "0002_alert_and_event"),
        ("cases", "0005_models_moved_to_alerts"),
    ]

    operations = [
        migrations.RunPython(rename_database_names, migrations.RunPython.noop),
    ]
