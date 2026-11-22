"""The Alertmanager webhook endpoint. It authenticates with the alert source's bearer token."""

from __future__ import annotations

import logging

from django.contrib.auth.decorators import login_not_required
from django.db import transaction
from django.http import HttpRequest, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from ops_desk.alerts.alertmanager import FingerprintLabels, MalformedPayloadError, parse_webhook
from ops_desk.alerts.models import AlertSource
from ops_desk.audit.log import record_refused_request
from ops_desk.cases.ingestion import ingest
from ops_desk.settings_store.store import current_value
from ops_desk.tenancy.models import Environment

logger = logging.getLogger(__name__)

BEARER_PREFIX = "Bearer "


def bearer_token(request: HttpRequest) -> str:
    """Return the token from the `Authorization: Bearer` header, or an empty string."""
    header = request.headers.get("Authorization", "")
    if not header.startswith(BEARER_PREFIX):
        return ""
    return header.removeprefix(BEARER_PREFIX).strip()


def fingerprint_labels(environment: Environment) -> FingerprintLabels:
    return FingerprintLabels(
        host=str(current_value(environment, "alert_host_label")),
        service=str(current_value(environment, "alert_service_label")),
    )


def refuse(request: HttpRequest, token: str) -> JsonResponse:
    """Answer 401, and record the refusal in the log and the audit log without the token."""
    reason = "unknown token" if token else "missing token"
    client_address = request.META.get("REMOTE_ADDR", "")
    logger.warning(f"Refused webhook call to {request.path} from {client_address}: {reason}")
    record_refused_request(
        client_address=client_address,
        action="alert_source.auth_refused",
        payload={"reason": reason, "path": request.path},
    )
    return JsonResponse({"error": "invalid token"}, status=401)


@csrf_exempt
@login_not_required
@require_POST
def alertmanager_webhook(request: HttpRequest) -> JsonResponse:
    """Ingest each alert. Answer 200 only after every case and comment is stored.

    The body lists the cases opened and the cases that got a repeat or recovery comment.
    """
    token = bearer_token(request)
    source = AlertSource.authenticate(token)
    if source is None:
        return refuse(request, token)
    try:
        alerts = parse_webhook(request.body, fingerprint_labels(source.environment))
    except MalformedPayloadError as error:
        logger.warning(f"Alert source {source.pk} sent a malformed body: {error}")
        return JsonResponse({"error": str(error)}, status=400)
    with transaction.atomic():
        outcomes = [ingest(alert, source.environment, source) for alert in alerts]
    done = [outcome for outcome in outcomes if outcome is not None]
    opened = [outcome.case.pk for outcome in done if outcome.opened]
    updated = [outcome.case.pk for outcome in done if not outcome.opened]
    return JsonResponse({"opened": opened, "updated": list(dict.fromkeys(updated))})
