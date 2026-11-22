"""URL routes for alert source webhooks."""

from __future__ import annotations

from django.urls import path

from ops_desk.alerts.webhook import alertmanager_webhook

urlpatterns = [
    path("hooks/alertmanager/", alertmanager_webhook, name="alertmanager-webhook"),
]
