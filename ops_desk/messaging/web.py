"""The chat links page: see your linked chat accounts and get a one-time link code."""

from __future__ import annotations

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render

from ops_desk.messaging.linking import issue_code, link_instructions
from ops_desk.messaging.models import ChatAccountLink


def chat_link_page(request: HttpRequest) -> HttpResponse:
    """GET shows the links. POST also shows a new code. `LoginRequiredMiddleware` guards it."""
    context: dict[str, object] = {
        "links": ChatAccountLink.objects.filter(user=request.user).order_by("linked_at"),
    }
    if request.method == "POST":
        issued = issue_code(request.user)
        context["code"] = issued.code
        context["instructions"] = link_instructions(issued.code)
    return render(request, "messaging/chat_links.html", context)
