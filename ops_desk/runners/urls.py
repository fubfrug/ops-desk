"""URL routes for runners, included from the root URLconf."""

from __future__ import annotations

from django.urls import path

from ops_desk.runners import api, web
from runner_protocol.endpoints import ENROLL_PATH

urlpatterns = [
    path("runners/", web.runner_page, name="runners"),
    path("runners/enroll/", web.enroll_page, name="runner-enroll"),
    path("runners/<int:runner_id>/revoke/", web.revoke_page, name="runner-revoke"),
    path("api/runners/", api.runner_list, name="api-runner-list"),
    path("api/runners/enrollment-tokens/", api.create_token, name="api-runner-token-create"),
    path(ENROLL_PATH.lstrip("/"), api.enroll, name="api-runner-enroll"),
    path("api/runners/<int:runner_id>/revoke/", api.revoke, name="api-runner-revoke"),
]
