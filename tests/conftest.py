"""Shared fixtures: one organization with `staging` and `production`, and users with roles."""

from __future__ import annotations

import pytest
from django.contrib.auth.models import User

from ops_desk.tenancy.models import Environment, EnvironmentRole, Organization, Role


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
