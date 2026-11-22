"""URL routes for the case API and the case pages."""

from __future__ import annotations

from django.urls import path

from ops_desk.cases import api, web

urlpatterns = [
    path("cases/", web.case_list_page, name="cases"),
    path("cases/<int:case_id>/", web.case_page, name="case"),
    path("cases/<int:case_id>/comments/", web.comment_from_form, name="case-comment"),
    path("cases/<int:case_id>/resolve/", web.resolve_from_form, name="case-resolve"),
    path("api/cases/", api.case_list, name="api-case-list"),
    path("api/cases/<int:case_id>/", api.case_detail, name="api-case-detail"),
    path("api/cases/<int:case_id>/comments/", api.case_comment, name="api-case-comment"),
    path("api/cases/<int:case_id>/resolve/", api.case_resolve, name="api-case-resolve"),
]
