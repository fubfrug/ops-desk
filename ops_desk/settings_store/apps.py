"""Django app config for settings and pins. Loads the pin file when the core starts."""

from __future__ import annotations

from django.apps import AppConfig
from django.conf import settings

from ops_desk.settings_store.pins import install_pins, load_pin_file


class SettingsStoreConfig(AppConfig):
    """Registers the settings models under the `settings_store` app label."""

    name = "ops_desk.settings_store"
    label = "settings_store"

    def ready(self) -> None:
        """Load the pin file named by `SETTINGS_PIN_FILE`. A bad file stops startup."""
        install_pins(load_pin_file(settings.SETTINGS_PIN_FILE))
