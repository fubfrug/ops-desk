"""The case API reads cases through the scoping layer: other environments' cases do not exist."""

from __future__ import annotations

import pytest
from alertmanager_payloads import open_case
from django.contrib.auth.models import User
from django.test import Client


@pytest.mark.django_db
def test_case_list_without_login_is_refused(client: Client) -> None:
    response = client.get("/api/cases/")

    assert response.status_code == 401


def test_staging_user_reads_a_staging_case(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    case_id = open_case(client, staging_source_token)
    client.force_login(staging_user)

    response = client.get(f"/api/cases/{case_id}/")

    assert response.status_code == 200
    assert response.json()["id"] == case_id
    assert response.json()["environment"] == "staging"


def test_staging_case_is_invisible_to_production_user(
    client: Client, staging_source_token: str, production_user: User
) -> None:
    case_id = open_case(client, staging_source_token)
    client.force_login(production_user)

    listed = client.get("/api/cases/")
    read = client.get(f"/api/cases/{case_id}/")

    assert listed.json()["cases"] == []
    assert read.status_code == 404


def test_hidden_case_and_missing_case_answer_the_same(
    client: Client, staging_source_token: str, production_user: User
) -> None:
    case_id = open_case(client, staging_source_token)
    client.force_login(production_user)

    hidden = client.get(f"/api/cases/{case_id}/")
    missing = client.get(f"/api/cases/{case_id + 1000}/")

    assert (hidden.status_code, hidden.json()) == (missing.status_code, missing.json())


def test_each_source_opens_cases_only_in_its_own_environment(
    client: Client,
    staging_source_token: str,
    production_source_token: str,
    staging_user: User,
    production_user: User,
) -> None:
    staging_case = open_case(client, staging_source_token)
    production_case = open_case(client, production_source_token)

    client.force_login(staging_user)
    staging_ids = [case["id"] for case in client.get("/api/cases/").json()["cases"]]
    client.force_login(production_user)
    production_ids = [case["id"] for case in client.get("/api/cases/").json()["cases"]]

    assert staging_ids == [staging_case]
    assert production_ids == [production_case]
