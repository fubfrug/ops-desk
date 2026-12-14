"""Rename the case jobs that are still queued or running, so no job is lost at upgrade.

Release 0.1.0 queued `triage_case(case_id=...)`, `post_case_event`, and
`autoclose_resolved_cases`, with locks such as `case-triage:7` and `case-topic:7`. The worker
of this release knows only the alert names (ADR 0024). This migration renames the task, the
`case_id` argument, and the locks of every job that has not finished. A job that has
finished stays as it ran.
"""

from __future__ import annotations

from django.db import migrations

# Statuses of a job that has not finished. `aborting` is a running job asked to stop.
UNFINISHED = "status IN ('todo', 'doing', 'aborting')"

FORWARD = f"""
UPDATE procrastinate_jobs SET task_name = 'triage_alert',
    args = (args - 'case_id') || jsonb_build_object('alert_id', args -> 'case_id')
    WHERE task_name = 'triage_case' AND args ? 'case_id' AND {UNFINISHED};
UPDATE procrastinate_jobs SET task_name = 'post_alert_event'
    WHERE task_name = 'post_case_event' AND {UNFINISHED};
UPDATE procrastinate_jobs SET task_name = 'autoclose_resolved_alerts',
    queueing_lock = 'autoclose_resolved_alerts'
    WHERE task_name = 'autoclose_resolved_cases' AND {UNFINISHED};
UPDATE procrastinate_jobs SET lock = 'alert-' || substr(lock, length('case-') + 1)
    WHERE (lock LIKE 'case-triage:%' OR lock LIKE 'case-topic:%') AND {UNFINISHED};
UPDATE procrastinate_jobs
    SET queueing_lock = 'alert-' || substr(queueing_lock, length('case-') + 1)
    WHERE queueing_lock LIKE 'case-triage:%' AND {UNFINISHED};
"""

BACKWARD = f"""
UPDATE procrastinate_jobs SET task_name = 'triage_case',
    args = (args - 'alert_id') || jsonb_build_object('case_id', args -> 'alert_id')
    WHERE task_name = 'triage_alert' AND args ? 'alert_id' AND {UNFINISHED};
UPDATE procrastinate_jobs SET task_name = 'post_case_event'
    WHERE task_name = 'post_alert_event' AND {UNFINISHED};
UPDATE procrastinate_jobs SET task_name = 'autoclose_resolved_cases',
    queueing_lock = 'autoclose_resolved_cases'
    WHERE task_name = 'autoclose_resolved_alerts' AND {UNFINISHED};
UPDATE procrastinate_jobs SET lock = 'case-' || substr(lock, length('alert-') + 1)
    WHERE (lock LIKE 'alert-triage:%' OR lock LIKE 'alert-topic:%') AND {UNFINISHED};
UPDATE procrastinate_jobs
    SET queueing_lock = 'case-' || substr(queueing_lock, length('alert-') + 1)
    WHERE queueing_lock LIKE 'alert-triage:%' AND {UNFINISHED};
"""


class Migration(migrations.Migration):
    dependencies = [
        ("alerts", "0003_rename_case_database_names"),
        ("procrastinate", "0047_post_drop_id_lock_index"),
    ]

    operations = [
        migrations.RunSQL(FORWARD, BACKWARD),
    ]
