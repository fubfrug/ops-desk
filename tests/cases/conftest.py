"""Fixtures for alert ingestion: an alert source in `staging` and one in `production`."""

from __future__ import annotations

import pytest

from ops_desk.alerts.models import AlertSource
from ops_desk.tenancy.models import Environment


@pytest.fixture
def staging_source_token(staging: Environment) -> str:
    """The bearer token of an alert source that belongs to `staging`."""
    _source, token = AlertSource.issue(environment=staging, name="staging alertmanager")
    return token


@pytest.fixture
def production_source_token(production: Environment) -> str:
    """The bearer token of an alert source that belongs to `production`."""
    _source, token = AlertSource.issue(environment=production, name="production alertmanager")
    return token
