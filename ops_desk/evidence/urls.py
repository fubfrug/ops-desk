"""URL routes for evidence tools, included from the root URLconf."""

from __future__ import annotations

from django.urls import path

from ops_desk.evidence import api, mcp

urlpatterns = [
    path("mcp/cases/<int:case_id>/", mcp.case_mcp_endpoint, name="case-mcp"),
    path("api/cases/<int:case_id>/tool-calls/", api.case_tool_calls, name="api-case-tool-calls"),
]
