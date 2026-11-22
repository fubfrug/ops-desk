"""JSON API for runners: list, create enrollment tokens, enroll, and revoke."""

from __future__ import annotations

import json
import logging
from datetime import datetime

from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.models import AbstractBaseUser
from django.db.models import QuerySet
from django.http import HttpRequest, JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from ops_desk.api_view import api_view
from ops_desk.audit.log import record_refused_request
from ops_desk.runners.access import managed_environment, managed_runner
from ops_desk.runners.enrollment import (
    EnrollmentRefusedError,
    create_enrollment_token,
    enroll_runner,
)
from ops_desk.runners.lifecycle import revoke_runner
from ops_desk.runners.models import Runner
from ops_desk.tenancy.identity import UserIdentity
from ops_desk.tenancy.scoping import scoped
from runner_protocol.signing import InvalidPublicKeyError

logger = logging.getLogger(__name__)


class BadRequestError(ValueError):
    """The request body is not the JSON object the endpoint expects."""


def json_fields(request: HttpRequest, *names: str) -> dict[str, str]:
    """Return the named string fields from a JSON object body.

    Raises:
        BadRequestError: the body is not a JSON object, or a field is missing or not a string.
    """
    try:
        body = json.loads(request.body)
    except json.JSONDecodeError as error:
        raise BadRequestError("body is not JSON") from error
    if not isinstance(body, dict):
        raise BadRequestError("body is not a JSON object")
    for name in names:
        if not isinstance(body.get(name), str) or not body[name]:
            raise BadRequestError(f"field {name!r} must be a non-empty string")
    return {name: body[name] for name in names}


def runner_as_json(runner: Runner, now: datetime) -> dict[str, object]:
    return {
        "id": str(runner.pk),
        "name": runner.name,
        "environment": runner.environment.slug,
        "state": runner.state(now),
        "protocol_version": runner.protocol_version,
        "runner_version": runner.runner_version,
        "public_key": runner.public_key,
        "enrolled_at": runner.enrolled_at.isoformat(),
        "last_seen_at": runner.last_seen_at.isoformat() if runner.last_seen_at else None,
    }


def runners_in_scope(user: AbstractBaseUser) -> QuerySet[Runner]:
    runners = Runner.objects.select_related("environment").order_by("environment__slug", "name")
    return scoped(runners, UserIdentity(user))


@require_GET
@api_view
def runner_list(request: HttpRequest) -> JsonResponse:
    now = timezone.now()
    runners = runners_in_scope(request.user)
    return JsonResponse({"runners": [runner_as_json(runner, now) for runner in runners]})


@require_POST
@api_view
def create_token(request: HttpRequest) -> JsonResponse:
    try:
        fields = json_fields(request, "environment")
    except BadRequestError as error:
        return JsonResponse({"error": str(error)}, status=400)
    environment = managed_environment(request.user, fields["environment"])
    issued = create_enrollment_token(request.user, environment)
    body = {
        "token": issued.token,
        "environment": environment.slug,
        "expires_at": issued.expires_at.isoformat(),
    }
    return JsonResponse(body, status=201)


@csrf_exempt
@login_not_required
@require_POST
def enroll(request: HttpRequest) -> JsonResponse:
    """Enroll a runner. The one-time token in the body is the only credential."""
    try:
        fields = json_fields(request, "token", "public_key", "name")
        runner = enroll_runner(fields["token"], fields["public_key"], fields["name"])
    except (BadRequestError, InvalidPublicKeyError) as error:
        return JsonResponse({"error": str(error)}, status=400)
    except EnrollmentRefusedError as error:
        return refuse_enrollment(request, str(error))
    body = {"runner_id": str(runner.pk), "environment": runner.environment.slug}
    return JsonResponse(body, status=201)


def refuse_enrollment(request: HttpRequest, reason: str) -> JsonResponse:
    """Answer 403, and log and audit the refusal without the offered token (ADR 0010)."""
    client_address = request.META.get("REMOTE_ADDR", "")
    logger.warning(f"Refused runner enrollment from {client_address}: {reason}")
    record_refused_request(
        client_address=client_address,
        action="runner.enroll_refused",
        payload={"reason": reason, "path": request.path},
    )
    return JsonResponse({"error": reason}, status=403)


@require_POST
@api_view
def revoke(request: HttpRequest, runner_id: int) -> JsonResponse:
    """Revoke the runner and drop its connection. Revoking twice answers the same."""
    runner = managed_runner(request.user, runner_id)
    revoke_runner(request.user, runner)
    return JsonResponse(runner_as_json(runner, timezone.now()))
