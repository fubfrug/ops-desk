"""JSON API for settings. Every request goes through the scoping layer."""

from __future__ import annotations

import json

from django.http import Http404, HttpRequest, JsonResponse
from django.views.decorators.http import require_GET, require_http_methods

from ops_desk.api_view import api_view
from ops_desk.settings_store.registry import InvalidSettingValueError
from ops_desk.settings_store.store import (
    EffectiveSetting,
    SettingPinnedError,
    SettingsChangeForbiddenError,
    UnknownSettingError,
    change_setting,
    settings_for,
)
from ops_desk.tenancy.identity import UserIdentity
from ops_desk.tenancy.scoping import environment_in_scope


def setting_as_json(setting: EffectiveSetting) -> dict[str, object]:
    return {
        "key": setting.definition.key,
        "type": str(setting.definition.value_type),
        "value": setting.value,
        "default": setting.definition.default,
        "pinned": setting.pinned,
        "pin_source": setting.pin_source,
    }


@api_view
@require_GET
def settings_list(request: HttpRequest, environment_slug: str) -> JsonResponse:
    environment = environment_in_scope(UserIdentity(request.user), environment_slug)
    return JsonResponse(
        {"settings": [setting_as_json(setting) for setting in settings_for(environment)]}
    )


@api_view
@require_http_methods(["PUT"])
def setting_update(request: HttpRequest, environment_slug: str, key: str) -> JsonResponse:
    """Set one key. The body is `{"value": ...}`. A pinned key answers 409."""
    identity = UserIdentity(request.user)
    environment = environment_in_scope(identity, environment_slug)
    try:
        raw_value = json.loads(request.body)["value"]
    except ValueError, TypeError, KeyError:
        return JsonResponse({"error": 'body must be JSON like {"value": ...}'}, status=400)
    try:
        setting = change_setting(
            actor=identity, environment=environment, key=key, raw_value=raw_value
        )
    except SettingsChangeForbiddenError:
        return JsonResponse({"error": "your role may not change settings"}, status=403)
    except SettingPinnedError as error:
        return JsonResponse(
            {"error": "managed by code", "pin_source": error.pin_source}, status=409
        )
    except UnknownSettingError as error:
        raise Http404("not found") from error
    except InvalidSettingValueError as error:
        return JsonResponse({"error": str(error)}, status=400)
    return JsonResponse(setting_as_json(setting))
