"""Make the audit table append-only at the database level.

A statement-level trigger refuses every UPDATE and DELETE on `audit_auditentry`, whoever
sends it. TRUNCATE is not blocked: Django's test runner empties tables with TRUNCATE
between transactional tests, and only the table owner can truncate. ADR 0008 records this.
"""

from __future__ import annotations

from django.db import migrations

CREATE_TRIGGER = """
CREATE FUNCTION audit_entry_refuse_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'audit_auditentry is append-only: % refused', TG_OP;
END;
$$;

CREATE TRIGGER audit_entry_append_only
BEFORE UPDATE OR DELETE ON audit_auditentry
FOR EACH STATEMENT EXECUTE FUNCTION audit_entry_refuse_change();
"""

DROP_TRIGGER = """
DROP TRIGGER audit_entry_append_only ON audit_auditentry;
DROP FUNCTION audit_entry_refuse_change();
"""


class Migration(migrations.Migration):
    dependencies = [("audit", "0001_initial")]

    operations = [migrations.RunSQL(CREATE_TRIGGER, reverse_sql=DROP_TRIGGER)]
