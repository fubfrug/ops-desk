"""URL routes for the ops-desk core."""

from __future__ import annotations

from django.urls import include, path

from ops_desk import health
from ops_desk.audit import api as audit_api
from ops_desk.audit import web as audit_web

urlpatterns = [
    path("health/", health.health, name="health"),
    path("accounts/", include("django.contrib.auth.urls")),
    path("audit/", audit_web.audit_page, name="audit"),
    path("api/audit/", audit_api.audit_list, name="api-audit-list"),
    path("api/audit/<int:entry_id>/", audit_api.audit_detail, name="api-audit-detail"),
    path("", include("ops_desk.cases.urls")),
    path("", include("ops_desk.alerts.urls")),
]
