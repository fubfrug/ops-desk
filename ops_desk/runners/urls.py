"""URL routes for runners, included from the root URLconf."""

from __future__ import annotations

from django.urls import path

from ops_desk.runners import api

urlpatterns = [
    path("api/runners/", api.runner_list, name="api-runner-list"),
    path("api/runners/enrollment-tokens/", api.create_token, name="api-runner-token-create"),
    path("api/runners/enroll/", api.enroll, name="api-runner-enroll"),
    path("api/runners/<int:runner_id>/revoke/", api.revoke, name="api-runner-revoke"),
]
