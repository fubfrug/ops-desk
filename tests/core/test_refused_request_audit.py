"""Only a refused unauthenticated request may write an audit entry with no environment.

ADR 0010 allows the missing environment for that one actor type. These tests check that the
database still refuses it for every other actor, and that nobody reads such an entry.
"""

from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.test import Client

from ops_desk.audit.log import record_refused_request
from ops_desk.audit.models import AuditEntry
from ops_desk.tenancy.identity import ActorType


@pytest.mark.django_db
def test_database_refuses_a_user_entry_with_no_environment() -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        AuditEntry.objects.create(
            environment=None, actor_type=ActorType.USER, actor_id="1", action="alert.comment"
        )


def test_refused_request_entry_is_invisible_to_every_user(
    client: Client, staging_user: User
) -> None:
    record_refused_request(
        client_address="203.0.113.9", action="alert_source.auth_refused", payload={}
    )
    client.force_login(staging_user)

    response = client.get("/api/audit/")

    assert response.json()["entries"] == []
