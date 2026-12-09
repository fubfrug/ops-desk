"""The pin file: loaded at startup, it fixes settings by key, and the API cannot bypass it."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from django.apps import apps
from django.contrib.auth.models import User
from django.core.exceptions import ImproperlyConfigured
from django.test import Client
from pytest_django.fixtures import Settings

from ops_desk.tenancy.models import Environment

type LoadPins = Callable[[str], Path]


def start_app() -> None:
    """Run the settings app's startup hook, the way Django runs it when the core starts."""
    apps.get_app_config("settings_store").ready()


@pytest.fixture
def load_pins(tmp_path: Path, settings: Settings) -> Iterator[LoadPins]:
    """Write a pin file, point the core at it, and run startup. Teardown unloads the pins."""

    def write_and_start(toml_text: str) -> Path:
        pin_file = tmp_path / "pins.toml"
        pin_file.write_text(toml_text)
        settings.SETTINGS_PIN_FILE = str(pin_file)
        start_app()
        return pin_file

    yield write_and_start
    settings.SETTINGS_PIN_FILE = None
    start_app()


def setting_from_api(client: Client, environment_slug: str, key: str) -> dict[str, object]:
    response = client.get(f"/api/environments/{environment_slug}/settings/")
    return {setting["key"]: setting for setting in response.json()["settings"]}[key]


def test_pinned_key_reads_as_pinned_with_its_source_path(
    client: Client, staging: Environment, staging_user: User, load_pins: LoadPins
) -> None:
    pin_file = load_pins("[environments.staging]\nautoclose_window_days = 3\n")
    client.force_login(staging_user)

    setting = setting_from_api(client, "staging", "autoclose_window_days")

    assert setting["value"] == 3
    assert setting["pinned"] is True
    assert setting["pin_source"] == str(pin_file)


def test_pin_for_one_environment_leaves_another_unpinned(
    client: Client, production: Environment, production_user: User, load_pins: LoadPins
) -> None:
    load_pins("[environments.staging]\nautoclose_window_days = 3\n")
    client.force_login(production_user)

    setting = setting_from_api(client, "production", "autoclose_window_days")

    assert setting["value"] == 7
    assert setting["pinned"] is False


def test_api_write_to_pinned_key_is_refused_and_changes_nothing(
    client: Client, staging: Environment, staging_user: User, load_pins: LoadPins
) -> None:
    pin_file = load_pins('[environments.staging]\ntriage_model = "sonnet"\n')
    client.force_login(staging_user)

    response = client.put(
        "/api/environments/staging/settings/triage_model/",
        {"value": "haiku"},
        content_type="application/json",
    )

    assert response.status_code == 409
    assert response.json() == {"error": "managed by code", "pin_source": str(pin_file)}
    assert setting_from_api(client, "staging", "triage_model")["value"] == "sonnet"
    assert client.get("/api/audit/?environment=staging").json()["entries"] == []


def test_pin_wins_over_a_value_stored_before_the_pin(
    client: Client, staging: Environment, staging_user: User, load_pins: LoadPins
) -> None:
    client.force_login(staging_user)
    client.put(
        "/api/environments/staging/settings/autoclose_window_days/",
        {"value": 10},
        content_type="application/json",
    )
    load_pins("[environments.staging]\nautoclose_window_days = 3\n")

    assert setting_from_api(client, "staging", "autoclose_window_days")["value"] == 3


def test_no_pin_file_configured_pins_nothing(
    client: Client, staging: Environment, staging_user: User, settings: Settings
) -> None:
    settings.SETTINGS_PIN_FILE = None
    start_app()
    client.force_login(staging_user)

    assert setting_from_api(client, "staging", "autoclose_window_days")["pinned"] is False


@pytest.mark.parametrize(
    "toml_text",
    [
        "[environments.staging]\nno_such_setting = 3\n",
        '[environments.staging]\nautoclose_window_days = "three"\n',
        "[environments.staging]\nautoclose_window_days = 0\n",
        "autoclose_window_days = 3\n",
        "[environments.staging\n",
    ],
    ids=["unknown key", "wrong type", "below minimum", "outside an environment", "bad toml"],
)
def test_bad_pin_file_stops_startup(load_pins: LoadPins, toml_text: str) -> None:
    with pytest.raises(ImproperlyConfigured):
        load_pins(toml_text)


def test_missing_pin_file_stops_startup(tmp_path: Path, settings: Settings) -> None:
    settings.SETTINGS_PIN_FILE = str(tmp_path / "absent.toml")

    with pytest.raises(ImproperlyConfigured):
        start_app()

    settings.SETTINGS_PIN_FILE = None
    start_app()


def test_a_pin_under_an_old_case_key_pins_the_new_key_and_warns(
    client: Client,
    staging: Environment,
    staging_user: User,
    load_pins: LoadPins,
    caplog: pytest.LogCaptureFixture,
) -> None:
    load_pins("[environments.staging]\ncase_token_budget = 1234\n")
    client.force_login(staging_user)

    setting = setting_from_api(client, "staging", "alert_token_budget")

    assert setting["value"] == 1234
    assert setting["pinned"] is True
    assert "case_token_budget" in caplog.text
    assert "alert_token_budget" in caplog.text


def test_a_pin_file_with_both_the_old_and_the_new_key_stops_startup(load_pins: LoadPins) -> None:
    with pytest.raises(ImproperlyConfigured, match="storm_alert_threshold"):
        load_pins("[environments.staging]\nstorm_case_threshold = 3\nstorm_alert_threshold = 4\n")
