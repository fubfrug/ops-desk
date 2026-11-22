"""JSON API for the audit log. Every response goes through the scoping layer."""

from __future__ import annotations

from django.http import HttpRequest, JsonResponse

from ops_desk.api_view import api_view
from ops_desk.audit.log import entries_in_scope
from ops_desk.audit.models import AuditEntry
from ops_desk.tenancy.identity import UserIdentity
from ops_desk.tenancy.scoping import get_in_scope


def entry_as_json(entry: AuditEntry) -> dict[str, object]:
    return {
        "id": entry.pk,
        "environment": entry.environment.slug,
        "actor_type": entry.actor_type,
        "actor_id": entry.actor_id,
        "action": entry.action,
        "target": {"type": entry.target_type, "id": entry.target_id},
        "payload": entry.payload,
        "at": entry.at.isoformat(),
    }


@api_view
def audit_list(request: HttpRequest) -> JsonResponse:
    """List entries, newest first. `?environment=<slug>` narrows to one readable environment."""
    entries = entries_in_scope(UserIdentity(request.user), request.GET.get("environment"))
    return JsonResponse({"entries": [entry_as_json(entry) for entry in entries]})


@api_view
def audit_detail(request: HttpRequest, entry_id: int) -> JsonResponse:
    identity = UserIdentity(request.user)
    entry = get_in_scope(AuditEntry.objects.select_related("environment"), identity, pk=entry_id)
    return JsonResponse(entry_as_json(entry))
