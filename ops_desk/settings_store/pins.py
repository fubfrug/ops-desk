"""The pin file: a TOML file, loaded once at startup, that fixes settings by key.

The environment owner deploys the file (with Ansible, in Floor Watch) and points the core at
it with the `OPS_DESK_PIN_FILE` environment variable. Each table names one environment by
slug:

    [environments.production]
    autoclose_window_days = 7
    triage_model = "sonnet"

A bad file stops startup. An unknown key, a value of the wrong type, or a key outside an
`[environments.<slug>]` table raises `ImproperlyConfigured`, so a typo cannot leave a setting
silently unpinned. A slug that matches no environment pins nothing.
"""

from __future__ import annotations

import logging
import tomllib
from dataclasses import dataclass
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

from ops_desk.settings_store.registry import REGISTRY, InvalidSettingValueError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Pin:
    """One pinned value and the file that pins it."""

    value: int | str
    source: str


@dataclass(frozen=True)
class PinSet:
    """Every pin from one pin file, keyed by environment slug, then setting key."""

    by_environment: dict[str, dict[str, Pin]]

    def pin_for(self, environment_slug: str, key: str) -> Pin | None:
        return self.by_environment.get(environment_slug, {}).get(key)


NO_PINS = PinSet(by_environment={})

# Set at startup by `SettingsStoreConfig.ready()`. Read it only through `active_pins()`.
_active_pins: PinSet = NO_PINS


def active_pins() -> PinSet:
    return _active_pins


def install_pins(pins: PinSet) -> None:
    # The pins are process-wide state, set once at startup (and again by tests).
    global _active_pins
    _active_pins = pins


def load_pin_file(path: str | None) -> PinSet:
    """Read and check the pin file at `path`. `None` means the deployment pins nothing.

    Raises:
        ImproperlyConfigured: the file is missing, is not valid TOML, or pins a bad value.
    """
    if path is None:
        return NO_PINS
    document = read_toml(path)
    environments = document.pop("environments", {})
    if document or not isinstance(environments, dict):
        raise ImproperlyConfigured(f"{path}: put every pin under [environments.<slug>]")
    pins = PinSet(
        by_environment={
            slug: pins_for_environment(path, slug, table) for slug, table in environments.items()
        }
    )
    logger.info("Loaded pins for %s environment(s) from %s", len(pins.by_environment), path)
    return pins


def read_toml(path: str) -> dict[str, object]:
    try:
        return tomllib.loads(Path(path).read_text())
    except OSError as error:
        raise ImproperlyConfigured(f"cannot read pin file {path}: {error}") from error
    except tomllib.TOMLDecodeError as error:
        raise ImproperlyConfigured(f"pin file {path} is not valid TOML: {error}") from error


def pins_for_environment(path: str, slug: str, table: object) -> dict[str, Pin]:
    if not isinstance(table, dict):
        raise ImproperlyConfigured(f"{path}: [environments.{slug}] must be a table")
    return {key: checked_pin(path, slug, key, raw) for key, raw in table.items()}


def checked_pin(path: str, slug: str, key: str, raw: object) -> Pin:
    definition = REGISTRY.get(key)
    if definition is None:
        raise ImproperlyConfigured(f"{path}: [environments.{slug}] pins unknown setting {key!r}")
    try:
        return Pin(value=definition.parse(raw), source=path)
    except InvalidSettingValueError as error:
        raise ImproperlyConfigured(f"{path}: [environments.{slug}] {error}") from error
