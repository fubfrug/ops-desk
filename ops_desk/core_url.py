"""Turn the core's public URL (`OPS_DESK_CORE_URL`) into the origin a browser sends."""

from __future__ import annotations

from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured


def browser_origin(core_url: str) -> str:
    """Return `scheme://host[:port]` of the URL, the form of a browser's `Origin` header.

    Raises:
        ImproperlyConfigured: the URL has no scheme or no host, such as `ops.example.com`.
    """
    parts = urlsplit(core_url)
    if not parts.scheme or not parts.netloc:
        raise ImproperlyConfigured(
            f"OPS_DESK_CORE_URL must be a full URL such as https://ops.example.com, "
            f"not {core_url!r}"
        )
    return f"{parts.scheme}://{parts.netloc}"
