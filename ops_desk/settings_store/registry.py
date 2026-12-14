"""The registry of known setting keys: each key's type, default, and allowed values.

A key that is not in `REGISTRY` does not exist. The API, the web UI, and the pin file all
refuse it. A later ticket that needs a new setting adds one `SettingDefinition` here.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class SettingType(StrEnum):
    """The value types a setting can have. The API reports a key's type by this name."""

    INT = "int"
    STR = "str"


class InvalidSettingValueError(ValueError):
    """A value does not fit its key's type or allowed range."""


@dataclass(frozen=True)
class SettingDefinition:
    """One known setting key.

    `minimum` applies to `INT` keys only. `None` means any integer is allowed.
    """

    key: str
    value_type: SettingType
    default: int | str
    description: str
    minimum: int | None = None

    def parse(self, raw: object) -> int | str:
        """Return `raw` as this key's type.

        An `INT` key also takes a string of digits, because HTML forms and some config
        tools send numbers as text.

        Raises:
            InvalidSettingValueError: `raw` does not fit the type or is below `minimum`.
        """
        if self.value_type is SettingType.STR:
            return self._parse_str(raw)
        return self._parse_int(raw)

    def _parse_str(self, raw: object) -> str:
        if not isinstance(raw, str) or not raw.strip():
            raise InvalidSettingValueError(f"{self.key} must be a non-empty string")
        return raw.strip()

    def _parse_int(self, raw: object) -> int:
        if isinstance(raw, str) and raw.strip().lstrip("-").isdigit():
            raw = int(raw.strip())
        # bool is a subclass of int in Python, so refuse it by name.
        if isinstance(raw, bool) or not isinstance(raw, int):
            raise InvalidSettingValueError(f"{self.key} must be an integer")
        if self.minimum is not None and raw < self.minimum:
            raise InvalidSettingValueError(f"{self.key} must be at least {self.minimum}")
        return raw


SETTING_DEFINITIONS = [
    SettingDefinition(
        "autoclose_window_days",
        SettingType.INT,
        7,
        "Days a resolved alert stays resolved before it closes on its own.",
        minimum=1,
    ),
    SettingDefinition(
        "alert_host_label",
        SettingType.STR,
        "instance",
        "The Alertmanager label that names the host in an alert fingerprint.",
    ),
    SettingDefinition(
        "alert_service_label",
        SettingType.STR,
        "service",
        "The Alertmanager label that names the service in an alert fingerprint.",
    ),
    SettingDefinition(
        "alert_token_budget",
        SettingType.INT,
        200_000,
        "Model tokens one alert may use before its session stops.",
        minimum=1,
    ),
    SettingDefinition(
        "alert_time_budget_minutes",
        SettingType.INT,
        15,
        "Minutes one alert's agent session may run before it stops.",
        minimum=1,
    ),
    SettingDefinition(
        "storm_alert_threshold",
        SettingType.INT,
        5,
        "More than this many new alerts inside the storm window counts as a storm.",
        minimum=1,
    ),
    SettingDefinition(
        "storm_window_seconds",
        SettingType.INT,
        120,
        "The window, in seconds, for counting new alerts toward a storm.",
        minimum=1,
    ),
    SettingDefinition(
        "triage_model",
        SettingType.STR,
        "sonnet",
        "The model that runs triage.",
    ),
    SettingDefinition(
        "telegram_chat_id",
        SettingType.STR,
        "",
        "The Telegram supergroup that holds this environment's alert topics. Empty posts nothing.",
    ),
    SettingDefinition(
        "transcript_retention_days",
        SettingType.INT,
        365,
        "Days to keep agent transcripts before the purge job empties them.",
        minimum=1,
    ),
]

REGISTRY: dict[str, SettingDefinition] = {
    definition.key: definition for definition in SETTING_DEFINITIONS
}

# Keys that release 0.1.0 named after cases, and the key each one is now (ADR 0024). The pin
# file still accepts an old key, with a warning. A migration moved the stored values.
RENAMED_KEYS: dict[str, str] = {
    "case_token_budget": "alert_token_budget",
    "case_time_budget_minutes": "alert_time_budget_minutes",
    "storm_case_threshold": "storm_alert_threshold",
}
