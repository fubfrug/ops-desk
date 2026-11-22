"""Read and change settings. The JSON API, the web UI, and every other caller use this module.

A setting's value comes from the first of: its pin, its stored value, its registry default.
"""

from __future__ import annotations

from dataclasses import dataclass

from django.db import transaction

from ops_desk.audit.log import record
from ops_desk.settings_store.models import SettingValue
from ops_desk.settings_store.pins import active_pins
from ops_desk.settings_store.registry import REGISTRY, SETTING_DEFINITIONS, SettingDefinition
from ops_desk.tenancy.identity import UserIdentity
from ops_desk.tenancy.models import Environment, EnvironmentRole, Role

# Roles that may change settings. A viewer may only read them.
ROLES_THAT_CHANGE_SETTINGS = (Role.OPERATOR, Role.APPROVER)


class UnknownSettingError(LookupError):
    """The key is not in the registry."""


class SettingsChangeForbiddenError(PermissionError):
    """The user may read this environment's settings but not change them."""


class SettingPinnedError(Exception):
    """The key is pinned by the pin file, so no API or UI write may change it."""

    def __init__(self, key: str, pin_source: str) -> None:
        super().__init__(f"{key} is managed by code in {pin_source}")
        self.pin_source = pin_source


@dataclass(frozen=True)
class EffectiveSetting:
    """A setting as one environment sees it."""

    definition: SettingDefinition
    value: int | str
    pin_source: str | None

    @property
    def pinned(self) -> bool:
        return self.pin_source is not None


def settings_for(environment: Environment) -> list[EffectiveSetting]:
    """Every known setting for `environment`, in registry order."""
    stored = dict(SettingValue.objects.filter(environment=environment).values_list("key", "value"))
    return [effective(environment, definition, stored) for definition in SETTING_DEFINITIONS]


def setting_for(environment: Environment, key: str) -> EffectiveSetting:
    """One setting for `environment`.

    Raises:
        UnknownSettingError: `key` is not in the registry.
    """
    definition = definition_for(key)
    stored = dict(
        SettingValue.objects.filter(environment=environment, key=key).values_list("key", "value")
    )
    return effective(environment, definition, stored)


def current_value(environment: Environment, key: str) -> int | str:
    """The value `environment` uses for `key` right now. Other modules read settings here."""
    return setting_for(environment, key).value


def may_change_settings(identity: UserIdentity, environment: Environment) -> bool:
    return EnvironmentRole.objects.filter(
        user=identity.user, environment=environment, role__in=ROLES_THAT_CHANGE_SETTINGS
    ).exists()


def change_setting(
    *, actor: UserIdentity, environment: Environment, key: str, raw_value: object
) -> EffectiveSetting:
    """Store a new value for `key` in `environment` and write the audit entry.

    Only a user changes settings in slice 1. The caller has already checked that the user
    may read `environment`, through the scoping layer.

    Raises:
        SettingsChangeForbiddenError: the user's role in `environment` is viewer.
        UnknownSettingError: `key` is not in the registry.
        SettingPinnedError: the pin file pins `key` for `environment`.
        InvalidSettingValueError: `raw_value` does not fit the key's type or range.
    """
    if not may_change_settings(actor, environment):
        raise SettingsChangeForbiddenError(f"{actor.actor_id} may not change settings")
    definition = definition_for(key)
    pin = active_pins().pin_for(environment.slug, key)
    if pin is not None:
        raise SettingPinnedError(key, pin.source)
    new_value = definition.parse(raw_value)
    with transaction.atomic():
        old_value = setting_for(environment, key).value
        SettingValue.objects.update_or_create(
            environment=environment, key=key, defaults={"value": new_value}
        )
        record(
            actor=actor,
            environment=environment,
            action="setting.change",
            target_type="setting",
            target_id=key,
            payload={"old": old_value, "new": new_value},
        )
    return setting_for(environment, key)


def definition_for(key: str) -> SettingDefinition:
    try:
        return REGISTRY[key]
    except KeyError as error:
        raise UnknownSettingError(key) from error


def effective(
    environment: Environment, definition: SettingDefinition, stored: dict[str, object]
) -> EffectiveSetting:
    pin = active_pins().pin_for(environment.slug, definition.key)
    if pin is not None:
        return EffectiveSetting(definition=definition, value=pin.value, pin_source=pin.source)
    value = stored.get(definition.key, definition.default)
    return EffectiveSetting(definition=definition, value=value, pin_source=None)
