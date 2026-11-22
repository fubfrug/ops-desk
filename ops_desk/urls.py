"""URL routes for the ops-desk core."""

from __future__ import annotations

from django.urls import path

from ops_desk import health

urlpatterns = [
    path("health/", health.health, name="health"),
]
