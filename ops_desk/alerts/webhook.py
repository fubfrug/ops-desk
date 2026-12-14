"""The Alertmanager webhook endpoint. It authenticates with the alert source's bearer token."""

from __future__ import annotations

import logging

from django.contrib.auth.decorators import login_not_required
from django.db import transaction
from django.http import HttpRequest, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from ops_desk.alerts.alertmanager import FingerprintLabels, MalformedPayloadError, parse_webhook
from ops_desk.alerts.ingestion import ingest
from ops_desk.alerts.models import AlertSource
from ops_desk.audit.log import audit_refused_request
from ops_desk.bearer_auth import bearer_token
from ops_desk.settings_store.store import current_value
from ops_desk.tenancy.models import Environment

logger = logging.getLogger(__name__)


def fingerprint_labels(environment: Environment) -> FingerprintLabels:
    return FingerprintLabels(
        host=str(current_value(environment, "alert_host_label")),
        service=str(current_value(environment, "alert_service_label")),
    )


def refuse(request: HttpRequest, token: str) -> JsonResponse:
    """Answer 401, and record the refusal in the log and the audit log without the token."""
    reason = "unknown token" if token else "missing token"
    audit_refused_request(request, "alert_source.auth_refused", reason)
    return JsonResponse({"error": "invalid token"}, status=401)


@csrf_exempt
@login_not_required
@require_POST
def alertmanager_webhook(request: HttpRequest) -> JsonResponse:
    """Ingest each event. Answer 200 only after every alert and comment is stored.

    The body lists the alerts opened and the alerts that got a repeat or recovery comment.
    """
    token = bearer_token(request)
    source = AlertSource.authenticate(token)
    if source is None:
        return refuse(request, token)
    try:
        events = parse_webhook(request.body, fingerprint_labels(source.environment))
    except MalformedPayloadError as error:
        logger.warning(f"Alert source {source.pk} sent a malformed body: {error}")
        return JsonResponse({"error": str(error)}, status=400)
    with transaction.atomic():
        outcomes = [ingest(event, source.environment, source) for event in events]
    done = [outcome for outcome in outcomes if outcome is not None]
    opened = [outcome.alert.pk for outcome in done if outcome.opened]
    updated = [outcome.alert.pk for outcome in done if not outcome.opened]
    return JsonResponse({"opened": opened, "updated": list(dict.fromkeys(updated))})
