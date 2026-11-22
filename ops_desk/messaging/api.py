"""JSON API for chat account links. A user sees and creates only their own."""

from __future__ import annotations

from django.http import HttpRequest, JsonResponse
from django.views.decorators.http import require_GET, require_POST

from ops_desk.api_view import api_view
from ops_desk.messaging.linking import issue_code, link_instructions
from ops_desk.messaging.models import ChatAccountLink


@api_view
@require_GET
def link_list(request: HttpRequest) -> JsonResponse:
    """The chat accounts linked to the logged-in user."""
    links = ChatAccountLink.objects.filter(user=request.user).order_by("linked_at")
    return JsonResponse(
        {
            "links": [
                {
                    "provider": link.provider,
                    "external_id": link.external_id,
                    "linked_at": link.linked_at.isoformat(),
                }
                for link in links
            ]
        }
    )


@api_view
@require_POST
def link_code_create(request: HttpRequest) -> JsonResponse:
    """A new one-time link code. The response is the only place the code appears."""
    issued = issue_code(request.user)
    body = {
        "code": issued.code,
        "expires_at": issued.expires_at.isoformat(),
        "instructions": link_instructions(issued.code),
    }
    return JsonResponse(body, status=201)
