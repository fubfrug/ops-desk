"""Shared fixtures: one organization with `staging` and `production`, and users with roles."""

from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.db import connection

from ops_desk.tenancy.models import Environment, EnvironmentRole, Organization, Role

QUEUE_TABLES = (
    "procrastinate_events",
    "procrastinate_periodic_defers",
    "procrastinate_jobs",
    "procrastinate_workers",
)


@pytest.fixture
def empty_job_queue(transactional_db: None) -> None:
    """Empty Procrastinate's tables, and let the test commit for real.

    Django's test flush skips these tables because Procrastinate's models are unmanaged.
    """
    with connection.cursor() as cursor:
        cursor.execute(f"TRUNCATE {', '.join(QUEUE_TABLES)} RESTART IDENTITY CASCADE")


@pytest.fixture
def organization(db: None) -> Organization:
    return Organization.objects.create(name="Floor Watch", slug="floor-watch")


@pytest.fixture
def staging(organization: Organization) -> Environment:
    return Environment.objects.create(organization=organization, name="Staging", slug="staging")


@pytest.fixture
def production(organization: Organization) -> Environment:
    return Environment.objects.create(
        organization=organization, name="Production", slug="production"
    )


@pytest.fixture
def staging_user(staging: Environment) -> User:
    """A user who holds a role in `staging` and no role in `production`."""
    user = User.objects.create_user(username="stella", password="staging-pass")
    EnvironmentRole.objects.create(user=user, environment=staging, role=Role.OPERATOR)
    return user


@pytest.fixture
def production_user(production: Environment) -> User:
    """A user who holds a role in `production` and no role in `staging`."""
    user = User.objects.create_user(username="pat", password="production-pass")
    EnvironmentRole.objects.create(user=user, environment=production, role=Role.OPERATOR)
    return user
