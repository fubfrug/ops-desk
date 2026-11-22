"""The wrapper every JSON API view uses: Django login and JSON error responses."""

from __future__ import annotations

from collections.abc import Callable
from functools import wraps

from django.contrib.auth.decorators import login_not_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse

type View = Callable[..., HttpResponse]


def api_view(view: View) -> View:
    """Protect a JSON API view with Django login, and answer errors as JSON.

    The view opts out of `LoginRequiredMiddleware`, which would redirect to the HTML login
    page, and answers 401 JSON itself instead. An `Http404` from the scoping layer becomes
    the same 404 JSON body whether the record is missing or out of scope. `PermissionDenied`
    becomes 403 JSON.
    """

    @login_not_required
    @wraps(view)
    def guarded(request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
        if not request.user.is_authenticated:
            return JsonResponse({"error": "login required"}, status=401)
        try:
            return view(request, *args, **kwargs)
        except Http404:
            return JsonResponse({"error": "not found"}, status=404)
        except PermissionDenied as error:
            return JsonResponse({"error": str(error) or "forbidden"}, status=403)

    return guarded
