"""The settings page: edit unpinned settings, and see pinned ones as read-only with their file."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from django.apps import apps
from django.contrib.auth.models import User
from django.test import Client
from pytest_django.fixtures import Settings

from ops_desk.tenancy.models import Environment, EnvironmentRole, Role


@pytest.fixture
def staging_pin_file(tmp_path: Path, settings: Settings) -> Iterator[Path]:
    """Pin `triage_model` in staging, run startup, and unload the pins afterwards."""
    pin_file = tmp_path / "ops-desk-pins.toml"
    pin_file.write_text('[environments.staging]\ntriage_model = "opus"\n')
    settings.SETTINGS_PIN_FILE = str(pin_file)
    apps.get_app_config("settings_store").ready()
    yield pin_file
    settings.SETTINGS_PIN_FILE = None
    apps.get_app_config("settings_store").ready()


def row_for(page: str, key: str) -> str:
    """The HTML of the table row for `key`, so assertions look at that row only."""
    start = page.index(f'id="setting-staging-{key}"')
    return page[start : page.index("</tr>", start)]


@pytest.mark.django_db
def test_settings_page_without_login_redirects_to_login(client: Client) -> None:
    response = client.get("/settings/")

    assert response.status_code == 302
    assert response["Location"].startswith("/accounts/login/")


def test_pinned_setting_shows_read_only_with_managed_by_code_and_path(
    client: Client, staging: Environment, staging_user: User, staging_pin_file: Path
) -> None:
    client.force_login(staging_user)

    page = client.get("/settings/").content.decode()

    pinned_row = row_for(page, "triage_model")
    assert "managed by code" in pinned_row
    assert str(staging_pin_file) in pinned_row
    assert "opus" in pinned_row
    assert "<input" not in pinned_row
    assert "<input" in row_for(page, "autoclose_window_days")


def test_page_shows_only_environments_the_user_holds_a_role_in(
    client: Client, staging: Environment, production: Environment, staging_user: User
) -> None:
    client.force_login(staging_user)

    page = client.get("/settings/").content.decode()

    assert 'id="setting-staging-autoclose_window_days"' in page
    assert "production" not in page


def test_form_post_changes_an_unpinned_setting_and_audits_it(
    client: Client, staging: Environment, staging_user: User
) -> None:
    client.force_login(staging_user)

    response = client.post(
        "/settings/", {"environment": "staging", "key": "autoclose_window_days", "value": "4"}
    )

    assert response.status_code == 302
    page = client.get("/settings/").content.decode()
    assert 'value="4"' in row_for(page, "autoclose_window_days")
    entries = client.get("/api/audit/?environment=staging").json()["entries"]
    assert [entry["payload"] for entry in entries] == [{"old": 7, "new": 4}]


def test_form_post_to_a_pinned_setting_is_refused(
    client: Client, staging: Environment, staging_user: User, staging_pin_file: Path
) -> None:
    client.force_login(staging_user)

    response = client.post(
        "/settings/", {"environment": "staging", "key": "triage_model", "value": "haiku"}
    )

    assert response.status_code == 409
    assert "opus" in row_for(client.get("/settings/").content.decode(), "triage_model")


def test_form_post_with_a_bad_value_shows_the_error(
    client: Client, staging: Environment, staging_user: User
) -> None:
    client.force_login(staging_user)

    response = client.post(
        "/settings/", {"environment": "staging", "key": "autoclose_window_days", "value": "x"}
    )

    assert response.status_code == 400
    assert "must be an integer" in response.content.decode()


def test_form_post_for_another_environment_is_not_found(
    client: Client, staging: Environment, production: Environment, staging_user: User
) -> None:
    client.force_login(staging_user)

    response = client.post(
        "/settings/", {"environment": "production", "key": "autoclose_window_days", "value": "4"}
    )

    assert response.status_code == 404


def test_viewer_sees_settings_without_edit_controls(client: Client, staging: Environment) -> None:
    viewer = User.objects.create_user(username="vic", password="viewer-pass")
    EnvironmentRole.objects.create(user=viewer, environment=staging, role=Role.VIEWER)
    client.force_login(viewer)

    page = client.get("/settings/").content.decode()

    assert "<input" not in row_for(page, "autoclose_window_days")
