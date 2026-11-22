"""Web UI pages for cases. They read through the same scoping layer as the API."""

from __future__ import annotations

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render

from ops_desk.cases.scoped_reads import case_in_scope, cases_in_scope
from ops_desk.tenancy.identity import UserIdentity

PAGE_SIZE = 200


def case_list_page(request: HttpRequest) -> HttpResponse:
    """Show the newest cases. `LoginRequiredMiddleware` guards this page."""
    cases = cases_in_scope(UserIdentity(request.user))[:PAGE_SIZE]
    return render(request, "cases/list.html", {"cases": cases})


def case_page(request: HttpRequest, case_id: int) -> HttpResponse:
    """Show one case. A missing or out-of-scope case is a plain 404."""
    case = case_in_scope(UserIdentity(request.user), case_id)
    return render(request, "cases/detail.html", {"case": case})
