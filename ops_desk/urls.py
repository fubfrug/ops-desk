"""URL routes for the ops-desk core."""

from __future__ import annotations

from django.contrib.auth.decorators import login_not_required
from django.urls import include, path
from django.views.generic import RedirectView

from ops_desk import health, metrics
from ops_desk.audit import api as audit_api
from ops_desk.audit import web as audit_web
from ops_desk.settings_store import api as settings_api
from ops_desk.settings_store import web as settings_web

# `/` opens the case list. It needs no login itself, so a signed-out visitor lands on the sign-in
# page with `next=/cases/`.
front_page = login_not_required(RedirectView.as_view(pattern_name="cases"))

urlpatterns = [
    path("", front_page, name="front-page"),
    path("health/", health.health, name="health"),
    path("metrics/", metrics.metrics, name="metrics"),
    path("accounts/", include("django.contrib.auth.urls")),
    path("audit/", audit_web.audit_page, name="audit"),
    path("settings/", settings_web.settings_page, name="settings"),
    path("api/audit/", audit_api.audit_list, name="api-audit-list"),
    path("api/audit/<int:entry_id>/", audit_api.audit_detail, name="api-audit-detail"),
    path(
        "api/environments/<slug:environment_slug>/settings/",
        settings_api.settings_list,
        name="api-settings-list",
    ),
    path(
        "api/environments/<slug:environment_slug>/settings/<str:key>/",
        settings_api.setting_update,
        name="api-setting-update",
    ),
    path("", include("ops_desk.cases.urls")),
    path("", include("ops_desk.alerts.urls")),
    path("", include("ops_desk.runners.urls")),
    path("", include("ops_desk.evidence.urls")),
    path("", include("ops_desk.messaging.urls")),
]
