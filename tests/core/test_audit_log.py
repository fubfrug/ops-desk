"""The audit log refuses a write with no actor and refuses to change history.

These tests check the audit write path and the database rules behind it. No API endpoint
writes yet, so the write path is driven directly. The update and delete tests bypass the
write path on purpose: the database must refuse them even then.
"""

from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.db import DatabaseError, IntegrityError, transaction

from ops_desk.audit.log import MissingActorError, record
from ops_desk.audit.models import AuditEntry
from ops_desk.tenancy.identity import ActorType, UserIdentity
from ops_desk.tenancy.models import Environment


def record_comment(actor: UserIdentity | None, environment: Environment) -> AuditEntry:
    return record(
        actor=actor,
        environment=environment,
        action="alert.comment",
        target_type="alert",
        target_id="1",
        payload={"text": "first look"},
    )


def test_write_with_no_actor_fails(staging: Environment) -> None:
    with pytest.raises(MissingActorError):
        record_comment(None, staging)

    assert not AuditEntry.objects.exists()


def test_database_refuses_a_row_with_an_empty_actor_id(staging: Environment) -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        AuditEntry.objects.create(
            environment=staging, actor_type=ActorType.USER, actor_id="", action="alert.comment"
        )


def test_database_refuses_an_unknown_actor_type(staging: Environment) -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        AuditEntry.objects.create(
            environment=staging, actor_type="ghost", actor_id="1", action="alert.comment"
        )


def test_database_refuses_to_update_an_entry(staging: Environment, staging_user: User) -> None:
    entry = record_comment(UserIdentity(staging_user), staging)

    with pytest.raises(DatabaseError, match="append-only"), transaction.atomic():
        AuditEntry.objects.filter(pk=entry.pk).update(action="alert.resolve")

    entry.refresh_from_db()
    assert entry.action == "alert.comment"


def test_database_refuses_to_delete_an_entry(staging: Environment, staging_user: User) -> None:
    entry = record_comment(UserIdentity(staging_user), staging)

    with pytest.raises(DatabaseError, match="append-only"), transaction.atomic():
        AuditEntry.objects.filter(pk=entry.pk).delete()

    assert AuditEntry.objects.filter(pk=entry.pk).exists()
