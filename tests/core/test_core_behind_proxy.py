"""The core behind a reverse proxy on the Docker network: trusted headers and secure cookies.

uvicorn reads `X-Forwarded-Proto` only from the addresses in `FORWARDED_ALLOW_IPS`, which
`deploy/core/compose.yaml` sets from `OPS_DESK_TRUSTED_PROXIES` (default `127.0.0.1`). A proxy
on the host reaches the core from the Docker bridge gateway, such as `172.18.0.1`. These tests
load the app the way the image's `uvicorn --proxy-headers` command does.
"""

from __future__ import annotations

import asyncio
import re
from typing import Any

import pytest
import uvicorn
from asgiref.sync import async_to_sync
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.models import User
from django.http import HttpRequest, HttpResponse
from django.test import Client
from django.urls import path
from pytest_django.fixtures import Settings

PUBLIC_HOST = "ops.example.com"
BRIDGE_GATEWAY = "172.18.0.1"


@login_not_required
def report_scheme(request: HttpRequest) -> HttpResponse:
    return HttpResponse("secure" if request.is_secure() else "plain")


# This module is the URL conf while a test probes the scheme.
urlpatterns = [path("scheme/", report_scheme)]


def scheme_seen_by_django(
    monkeypatch: pytest.MonkeyPatch, trusted_proxies: str, client_address: str
) -> str:
    """Send one request through uvicorn's proxy-header handling and return what Django saw."""
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", trusted_proxies)
    config = uvicorn.Config("ops_desk.asgi:application", proxy_headers=True, lifespan="off")
    config.load()
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/scheme/",
        "raw_path": b"/scheme/",
        "query_string": b"",
        "headers": [(b"host", PUBLIC_HOST.encode()), (b"x-forwarded-proto", b"https")],
        "client": (client_address, 50000),
        "server": ("172.18.0.2", 8000),
    }
    return async_to_sync(run_once)(config.loaded_app, scope)


async def run_once(app: Any, scope: dict[str, Any]) -> str:
    sent: list[dict[str, Any]] = []
    requests = [{"type": "http.request", "body": b"", "more_body": False}]
    finished = asyncio.Event()

    async def receive() -> dict[str, Any]:
        if requests:
            return requests.pop()
        # Django listens for a disconnect while the view runs. Send it only after the reply.
        await finished.wait()
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)
        if message["type"] == "http.response.body" and not message.get("more_body"):
            finished.set()

    await app(scope, receive, send)
    return b"".join(message.get("body", b"") for message in sent).decode()


@pytest.fixture
def scheme_probe(settings: Settings) -> None:
    settings.ROOT_URLCONF = __name__
    settings.ALLOWED_HOSTS = [PUBLIC_HOST]


@pytest.mark.usefixtures("scheme_probe", "db")
@pytest.mark.parametrize("trusted_proxies", [BRIDGE_GATEWAY, "172.16.0.0/12"])
def test_a_trusted_proxy_makes_the_request_secure(
    monkeypatch: pytest.MonkeyPatch, trusted_proxies: str
) -> None:
    assert scheme_seen_by_django(monkeypatch, trusted_proxies, BRIDGE_GATEWAY) == "secure"


@pytest.mark.usefixtures("scheme_probe", "db")
def test_the_default_does_not_trust_the_bridge_gateway(monkeypatch: pytest.MonkeyPatch) -> None:
    assert scheme_seen_by_django(monkeypatch, "127.0.0.1", BRIDGE_GATEWAY) == "plain"


@pytest.mark.usefixtures("scheme_probe", "db")
def test_a_client_outside_the_trusted_range_cannot_claim_https(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert scheme_seen_by_django(monkeypatch, "172.16.0.0/12", "203.0.113.7") == "plain"


def test_sign_in_over_https_sets_secure_cookies(settings: Settings, staging_user: User) -> None:
    settings.ALLOWED_HOSTS = [PUBLIC_HOST]
    browser = Client(enforce_csrf_checks=True, HTTP_HOST=PUBLIC_HOST)
    form = browser.get("/accounts/login/")
    token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', form.content.decode())

    answer = browser.post(
        "/accounts/login/",
        {"username": "stella", "password": "staging-pass", "csrfmiddlewaretoken": token.group(1)},
        HTTP_ORIGIN=f"https://{PUBLIC_HOST}",
    )

    assert form.cookies["csrftoken"]["secure"] is True
    assert answer.cookies["sessionid"]["secure"] is True
