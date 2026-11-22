"""Shared fixtures: an organization with `staging` and `production`, users, and a fake clock."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from django.contrib.auth.models import User
from fake_clock import FakeClock

from ops_desk.clock import time_source
from ops_desk.tenancy.models import Environment, EnvironmentRole, Organization, Role


@pytest.fixture
def clock() -> Iterator[FakeClock]:
    """Stop the core's clock at 2026-11-22 12:00 UTC. Move it with `clock.advance(...)`."""
    fake = FakeClock(datetime(2026, 11, 22, 12, 0, tzinfo=UTC))
    with time_source(fake.now):
        yield fake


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
