"""URL routes for evidence tools, included from the root URLconf."""

from __future__ import annotations

from django.urls import path

from ops_desk.evidence import mcp

urlpatterns = [
    path("mcp/alerts/<int:alert_id>/", mcp.alert_mcp_endpoint, name="alert-mcp"),
]
