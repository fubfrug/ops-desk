"""URL routes for alert source webhooks, the alert API, and the alert pages."""

from __future__ import annotations

from django.urls import path, re_path

from ops_desk.alerts import api, old_paths, web
from ops_desk.alerts.webhook import alertmanager_webhook

urlpatterns = [
    path("hooks/alertmanager/", alertmanager_webhook, name="alertmanager-webhook"),
    path("alerts/", web.alert_list_page, name="alerts"),
    path("alerts/<int:alert_id>/", web.alert_page, name="alert"),
    path("alerts/<int:alert_id>/comments/", web.comment_from_form, name="alert-comment"),
    path("alerts/<int:alert_id>/resolve/", web.resolve_from_form, name="alert-resolve"),
    path("api/alerts/", api.alert_list, name="api-alert-list"),
    path("api/alerts/<int:alert_id>/", api.alert_detail, name="api-alert-detail"),
    path("api/alerts/<int:alert_id>/comments/", api.alert_comment, name="api-alert-comment"),
    path("api/alerts/<int:alert_id>/resolve/", api.alert_resolve, name="api-alert-resolve"),
    re_path(old_paths.OLD_PATH_PATTERN, old_paths.redirect_to_alerts),
]
