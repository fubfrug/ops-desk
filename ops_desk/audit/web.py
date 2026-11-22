"""Web UI pages for the audit log. They read through the same scoping layer as the API."""

from __future__ import annotations

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render

from ops_desk.audit.log import entries_in_scope
from ops_desk.tenancy.identity import UserIdentity

PAGE_SIZE = 200


def audit_page(request: HttpRequest) -> HttpResponse:
    """Show the newest audit entries. `LoginRequiredMiddleware` guards this page."""
    entries = entries_in_scope(UserIdentity(request.user))[:PAGE_SIZE]
    return render(request, "audit/list.html", {"entries": entries})
