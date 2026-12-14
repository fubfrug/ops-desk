"""Redirect the web, API, and MCP paths of release 0.1.0, which said `cases`, to `alerts`.

Scripts and bookmarks that still use `/cases/...`, `/api/cases/...`, or `/mcp/cases/...` get
`308 Permanent Redirect`, which keeps the method and the body, so a POST stays a POST. The
redirects stay until release 1.0 (ADR 0024).

The redirect reads and writes nothing, so it needs no login and no CSRF token. The new path
still checks both.
"""

from __future__ import annotations

from django.contrib.auth.decorators import login_not_required
from django.http import HttpRequest, HttpResponsePermanentRedirect
from django.views.decorators.csrf import csrf_exempt

# The path prefix (empty, `api/`, or `mcp/`), then the old word, then the rest of the path.
OLD_PATH_PATTERN = r"^(?P<prefix>(?:api/|mcp/)?)cases/(?P<rest>.*)$"


@csrf_exempt
@login_not_required
def redirect_to_alerts(
    request: HttpRequest, prefix: str, rest: str
) -> HttpResponsePermanentRedirect:
    """Answer 308 with the same path under `alerts/`, and the same query string."""
    new_path = f"/{prefix}alerts/{rest}"
    query = request.META.get("QUERY_STRING", "")
    if query:
        new_path = f"{new_path}?{query}"
    return HttpResponsePermanentRedirect(new_path, preserve_request=True)
