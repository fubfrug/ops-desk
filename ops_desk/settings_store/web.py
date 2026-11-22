"""The settings web page. It reads and writes through the same store as the JSON API."""

from __future__ import annotations

from dataclasses import dataclass

from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from ops_desk.settings_store.registry import InvalidSettingValueError
from ops_desk.settings_store.store import (
    EffectiveSetting,
    SettingPinnedError,
    SettingsChangeForbiddenError,
    UnknownSettingError,
    change_setting,
    may_change_settings,
    settings_for,
)
from ops_desk.tenancy.identity import UserIdentity
from ops_desk.tenancy.models import Environment
from ops_desk.tenancy.scoping import environment_in_scope, readable_environments


@dataclass(frozen=True)
class EnvironmentSettings:
    """One environment's section of the page."""

    environment: Environment
    settings: list[EffectiveSetting]
    can_change: bool


@require_http_methods(["GET", "POST"])
def settings_page(request: HttpRequest) -> HttpResponse:
    """Show every readable environment's settings. A POST changes one unpinned setting."""
    if request.method == "POST":
        return change_from_form(request)
    return render_page(request)


def change_from_form(request: HttpRequest) -> HttpResponse:
    """Apply one form post. Answers like the API: 404, 409, 403, or 400 on refusal."""
    identity = UserIdentity(request.user)
    environment = environment_in_scope(identity, request.POST.get("environment", ""))
    try:
        change_setting(
            actor=identity,
            environment=environment,
            key=request.POST.get("key", ""),
            raw_value=request.POST.get("value", ""),
        )
    except SettingPinnedError as error:
        return render_page(request, error=str(error), status=409)
    except SettingsChangeForbiddenError:
        return render_page(request, error="Your role may not change settings.", status=403)
    except InvalidSettingValueError as error:
        return render_page(request, error=str(error), status=400)
    except UnknownSettingError as error:
        raise Http404("not found") from error
    return redirect("settings")


def render_page(request: HttpRequest, error: str | None = None, status: int = 200) -> HttpResponse:
    identity = UserIdentity(request.user)
    sections = [
        EnvironmentSettings(
            environment=environment,
            settings=settings_for(environment),
            can_change=may_change_settings(identity, environment),
        )
        for environment in readable_environments(identity).order_by("slug")
    ]
    context = {"sections": sections, "error": error}
    return render(request, "settings_store/page.html", context, status=status)
