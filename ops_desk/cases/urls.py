"""URL routes for the case API and the case pages."""

from __future__ import annotations

from django.urls import path

from ops_desk.cases import api, web

urlpatterns = [
    path("cases/", web.case_list_page, name="cases"),
    path("cases/<int:case_id>/", web.case_page, name="case"),
    path("api/cases/", api.case_list, name="api-case-list"),
    path("api/cases/<int:case_id>/", api.case_detail, name="api-case-detail"),
]
