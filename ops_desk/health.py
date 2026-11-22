"""The health endpoint that Compose and monitoring poll. It needs no login.

It also names the running version, so an operator can check what an upgrade deployed.
"""

from __future__ import annotations

from django.contrib.auth.decorators import login_not_required
from django.http import HttpRequest, JsonResponse

from ops_desk.version import core_version


@login_not_required
def health(request: HttpRequest) -> JsonResponse:
    return JsonResponse({"status": "ok", "version": core_version()})
