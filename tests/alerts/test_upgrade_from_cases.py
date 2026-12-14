"""Upgrading an install of release 0.1.0, which stored cases, keeps every record as an alert.

Each test migrates the database back to the schema of release 0.1.0, writes rows there with
the historical models, and migrates forward to the current schema, as an upgrade does.

> **Critical invariant:** the upgrade never rewrites an audit entry. Entries written as
> `case.*` keep their target type and action (ADR 0024).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta

import pytest
from django.apps.registry import Apps
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from ops_desk.alerts.models import Alert, AlertState, Event
from ops_desk.audit.models import AuditEntry
from ops_desk.settings_store.store import current_value
from ops_desk.tenancy.models import Environment
from ops_desk.tickets.models import Comment, Ticket

# The last migration of each app that release 0.1.0 shipped.
RELEASE_0_1_0 = [
    ("alerts", "0001_initial"),
    ("cases", "0004_case_runbook_url"),
    ("agents", "0002_session_guards"),
    ("evidence", "0003_command_line_actor"),
    ("runbooks", "0003_dead_runbook_links"),
    ("tickets", "0001_initial"),
    ("messaging", "0002_chat_connection"),
    ("settings_store", "0002_remove_max_concurrent_agent_sessions"),
]

OPENED_AT = datetime(2026, 11, 22, 9, 0, tzinfo=UTC)

type Upgrade = Callable[[], None]


def migrate_to_latest() -> None:
    executor = MigrationExecutor(connection)
    executor.migrate(executor.loader.graph.leaf_nodes())


@pytest.fixture
def release_0_1_0(transactional_db: None) -> Iterator[Apps]:
    """Migrate back to release 0.1.0 and yield its historical models.

    Teardown migrates forward again, so a failed test leaves the current schema behind.
    """
    MigrationExecutor(connection).migrate(RELEASE_0_1_0)
    applied = MigrationExecutor(connection).loader.applied_migrations
    yield MigrationExecutor(connection).loader.project_state(list(applied)).apps
    migrate_to_latest()


@pytest.fixture
def upgrade() -> Upgrade:
    return migrate_to_latest


def old_environment(old: Apps, slug: str = "staging") -> object:
    organization = old.get_model("tenancy", "Organization").objects.create(
        name="Floor Watch", slug="floor-watch"
    )
    return old.get_model("tenancy", "Environment").objects.create(
        organization=organization, name=slug.title(), slug=slug
    )


def old_case(old: Apps, environment: object, **fields: object) -> object:
    defaults: dict[str, object] = {
        "title": "DiskFull on web-1",
        "state": "awaiting-human",
        "severity": "page",
        "fingerprint": "f" * 64,
        "alert_name": "DiskFull",
        "host": "web-1",
        "service": "postgres",
        "opened_at": OPENED_AT,
    }
    return old.get_model("cases", "Case").objects.create(
        environment=environment, **(defaults | fields)
    )


def old_audit_entry(old: Apps, case: object, action: str, minutes: int) -> object:
    return old.get_model("audit", "AuditEntry").objects.create(
        environment_id=case.environment_id,
        actor_type="alert_source",
        actor_id="1",
        action=action,
        target_type="case",
        target_id=str(case.pk),
        payload={"from": "open", "to": "triaging"} if action == "case.transition" else {},
        at=OPENED_AT + timedelta(minutes=minutes),
    )


def write_case_history(old: Apps) -> tuple[int, int]:
    """A closed case and a later case linked to it, with every kind of record a case holds.

    Returns the IDs of the earlier and the later case.
    """
    environment = old_environment(old)
    earlier = old_case(old, environment, state="closed", title="Earlier DiskFull")
    case = old_case(old, environment, earlier_case=earlier, firing_count=3)
    old.get_model("cases", "ReceivedAlert").objects.create(
        environment=environment, source_alert_id="am-1", starts_at=OPENED_AT, firing=True, case=case
    )
    ticket_fields = {"environment": environment, "case": case}
    old.get_model("tickets", "Ticket").objects.create(
        **ticket_fields, title=case.title, status="awaiting-human", severity="page"
    )
    old.get_model("tickets", "Comment").objects.create(
        **ticket_fields, author_type="user", author_name="stella", body="looking", at=OPENED_AT
    )
    old.get_model("evidence", "ToolCallRecord").objects.create(
        **ticket_fields, tool="prometheus_query", arguments={"query": "up"}, actor_type="user",
        actor_id="1", status="completed", output="1",
    )  # fmt: skip
    session = old.get_model("agents", "AgentSession").objects.create(
        **ticket_fields, token_hash="0" * 64, scopes=["case:read"], model="sonnet",
        expires_at=OPENED_AT, state="finished",
    )  # fmt: skip
    session.covered_cases.set([case])
    old.get_model("messaging", "CaseTopic").objects.create(
        **ticket_fields, provider="telegram", conversation="group:17"
    )
    old_audit_entry(old, case, "case.open", minutes=0)
    old_audit_entry(old, case, "case.transition", minutes=1)
    return earlier.pk, case.pk


def test_a_case_and_everything_on_it_becomes_an_alert_with_the_same_id(
    release_0_1_0: Apps, upgrade: Upgrade
) -> None:
    earlier_id, case_id = write_case_history(release_0_1_0)

    upgrade()

    alert = Alert.objects.get(pk=case_id)
    assert (alert.title, alert.state, alert.firing_count) == (
        "DiskFull on web-1",
        "awaiting-human",
        3,
    )
    assert alert.earlier_alert_id == earlier_id
    assert list(alert.later_alerts.all()) == []
    assert Alert.objects.get(pk=earlier_id).later_alerts.get() == alert
    assert Event.objects.get(source_alert_id="am-1").alert_id == case_id
    assert [comment.body for comment in Comment.objects.filter(alert=alert)] == ["looking"]
    assert Ticket.objects.get(alert=alert).title == "DiskFull on web-1"
    assert [call.output for call in alert.tool_calls.all()] == ["1"]
    [session] = alert.agent_sessions.all()
    assert list(session.covered_alerts.all()) == [alert]
    assert alert.topic.conversation == "group:17"


def test_the_upgrade_keeps_audit_entries_exactly_as_written(
    release_0_1_0: Apps, upgrade: Upgrade
) -> None:
    _earlier_id, case_id = write_case_history(release_0_1_0)

    upgrade()

    entries = AuditEntry.objects.filter(target_id=str(case_id)).order_by("at")
    assert [(entry.target_type, entry.action) for entry in entries] == [
        ("case", "case.open"),
        ("case", "case.transition"),
    ]


def test_new_ids_continue_after_the_old_case_ids(release_0_1_0: Apps, upgrade: Upgrade) -> None:
    _earlier_id, case_id = write_case_history(release_0_1_0)

    upgrade()

    environment = Environment.objects.get(slug="staging")
    assert Alert.objects.create(environment=environment, title="new").pk > case_id


def test_the_alert_state_check_still_holds_after_the_upgrade(
    release_0_1_0: Apps, upgrade: Upgrade
) -> None:
    _earlier_id, case_id = write_case_history(release_0_1_0)

    upgrade()

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT conname FROM pg_constraint WHERE conname LIKE %s", ["%state_is_known"]
        )
        names = {row[0] for row in cursor.fetchall()}
    assert "alert_state_is_known" in names
    assert "case_state_is_known" not in names
    assert set(AlertState.values) >= {"open", "closed"}
    assert Alert.objects.filter(pk=case_id).exists()


def test_no_table_index_or_constraint_name_says_case_after_the_upgrade(
    release_0_1_0: Apps, upgrade: Upgrade
) -> None:
    write_case_history(release_0_1_0)

    upgrade()

    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT relname FROM pg_class
            JOIN pg_namespace ON pg_namespace.oid = relnamespace
            WHERE nspname = current_schema() AND relname LIKE %s
                AND relname NOT LIKE 'django_%%' AND relname NOT LIKE 'procrastinate_%%'
            UNION ALL
            SELECT conname FROM pg_constraint
            WHERE connamespace = current_schema()::regnamespace AND conname LIKE %s
            """,
            ["%case%", "%case%"],
        )
        names = [row[0] for row in cursor.fetchall()]
    assert names == []


def test_a_stored_case_setting_reads_under_its_new_key(
    release_0_1_0: Apps, upgrade: Upgrade
) -> None:
    environment = old_environment(release_0_1_0)
    setting_value = release_0_1_0.get_model("settings_store", "SettingValue")
    setting_value.objects.create(environment=environment, key="case_token_budget", value=50_000)
    setting_value.objects.create(environment=environment, key="storm_case_threshold", value=9)

    upgrade()

    staging = Environment.objects.get(slug="staging")
    assert current_value(staging, "alert_token_budget") == 50_000
    assert current_value(staging, "storm_alert_threshold") == 9


def queue_old_job(
    task_name: str,
    args: dict[str, object],
    *,
    lock: str | None = None,
    queueing_lock: str | None = None,
    status: str = "todo",
) -> None:
    """Queue a job row as the worker of release 0.1.0 would find it."""
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO procrastinate_jobs"
            " (queue_name, task_name, args, lock, queueing_lock, status)"
            " VALUES ('default', %s, %s::jsonb, %s, %s, %s::procrastinate_job_status)",
            [task_name, json.dumps(args), lock, queueing_lock, status],
        )


def queued_jobs() -> list[tuple[str, dict[str, object], str | None, str | None]]:
    """Each job's task name, arguments, lock, and queueing lock, in the order queued."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT task_name, args::text, lock, queueing_lock FROM procrastinate_jobs ORDER BY id"
        )
        rows = cursor.fetchall()
    return [(task, json.loads(args), lock, queueing) for task, args, lock, queueing in rows]


@pytest.mark.usefixtures("empty_job_queue")
def test_a_queued_triage_case_job_runs_as_triage_alert(
    release_0_1_0: Apps,
    upgrade: Upgrade,
    run_jobs: Callable[[], None],
) -> None:
    environment = old_environment(release_0_1_0)
    case = old_case(release_0_1_0, environment, state="open")
    lock = f"case-triage:{case.pk}"
    queue_old_job("triage_case", {"case_id": case.pk}, lock=lock, queueing_lock=lock)

    upgrade()

    new_lock = f"alert-triage:{case.pk}"
    assert queued_jobs() == [("triage_alert", {"alert_id": case.pk}, new_lock, new_lock)]
    run_jobs()
    assert Alert.objects.get(pk=case.pk).state == AlertState.AWAITING_HUMAN


@pytest.mark.usefixtures("empty_job_queue")
def test_queued_topic_posts_and_autoclose_jobs_are_renamed(
    release_0_1_0: Apps, upgrade: Upgrade
) -> None:
    queue_old_job("post_case_event", {"audit_entry_id": 4}, lock="case-topic:7", status="doing")
    queue_old_job(
        "autoclose_resolved_cases", {"timestamp": 1}, queueing_lock="autoclose_resolved_cases"
    )

    upgrade()

    assert queued_jobs() == [
        ("post_alert_event", {"audit_entry_id": 4}, "alert-topic:7", None),
        ("autoclose_resolved_alerts", {"timestamp": 1}, None, "autoclose_resolved_alerts"),
    ]


@pytest.mark.usefixtures("empty_job_queue")
def test_a_finished_case_job_stays_as_it_ran(release_0_1_0: Apps, upgrade: Upgrade) -> None:
    queue_old_job("triage_case", {"case_id": 3}, lock="case-triage:3", status="succeeded")

    upgrade()

    assert queued_jobs() == [("triage_case", {"case_id": 3}, "case-triage:3", None)]
