"""The runner page: state and version of each runner, enrollment, and revoke.

It calls the same services as the JSON API. `LoginRequiredMiddleware` guards every view.
"""

from __future__ import annotations

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_POST

from ops_desk import clock
from ops_desk.runners.access import managed_environment, managed_runner
from ops_desk.runners.api import runners_in_scope
from ops_desk.runners.enrollment import IssuedToken, create_enrollment_token, enroll_command
from ops_desk.runners.lifecycle import revoke_runner
from ops_desk.tenancy.identity import UserIdentity
from ops_desk.tenancy.models import WRITING_ROLES
from ops_desk.tenancy.scoping import readable_environments


def page_context(request: HttpRequest, issued: IssuedToken | None = None) -> dict[str, object]:
    now = clock.now()
    runners = [(runner, runner.state(now)) for runner in runners_in_scope(request.user)]
    readable = readable_environments(UserIdentity(request.user))
    managed = readable.filter(roles__user=request.user, roles__role__in=WRITING_ROLES)
    managed = managed.distinct().order_by("slug")
    return {
        "runners": runners,
        "managed_environments": managed,
        "issued": issued,
        "enroll_command": enroll_command(issued.token) if issued else "",
        "core_url": settings.CORE_URL,
    }


@require_GET
def runner_page(request: HttpRequest) -> HttpResponse:
    return render(request, "runners/list.html", page_context(request))


@require_POST
def enroll_page(request: HttpRequest) -> HttpResponse:
    """Create a token and show it, with the enroll command, on this response only."""
    environment = managed_environment(request.user, request.POST.get("environment", ""))
    issued = create_enrollment_token(UserIdentity(request.user), environment, request.user)
    return render(request, "runners/list.html", page_context(request, issued))


@require_POST
def revoke_page(request: HttpRequest, runner_id: int) -> HttpResponse:
    revoke_runner(request.user, managed_runner(request.user, runner_id))
    return redirect("runners")
