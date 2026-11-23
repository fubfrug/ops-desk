"""Sign-in through a TLS reverse proxy: the browser's HTTPS origin passes the CSRF check.

The proxy ends TLS and sends plain HTTP to the core. Unless uvicorn trusts the proxy's
`X-Forwarded-Proto`, the core sees an `http` request that carries an `https` origin. So the
core trusts the origin of its public URL (`OPS_DESK_CORE_URL`) on its own. The tests run with
`OPS_DESK_CORE_URL=https://ops.example.com` (pyproject.toml).
"""

from __future__ import annotations

import re

import pytest
from django.contrib.auth.models import User
from django.core.exceptions import ImproperlyConfigured
from django.test import Client
from pytest_django.fixtures import Settings

from ops_desk.core_url import browser_origin

PUBLIC_HOST = "ops.example.com"


def test_the_origin_is_the_scheme_and_host_of_the_core_url() -> None:
    assert browser_origin("https://ops.example.com/") == "https://ops.example.com"
    assert browser_origin("http://10.0.0.5:8000/desk") == "http://10.0.0.5:8000"


def test_a_core_url_without_a_scheme_is_refused() -> None:
    with pytest.raises(ImproperlyConfigured, match="OPS_DESK_CORE_URL"):
        browser_origin("ops.example.com")


def test_sign_in_over_https_through_a_proxy_succeeds(
    settings: Settings, staging_user: User
) -> None:
    settings.ALLOWED_HOSTS = [PUBLIC_HOST]
    browser = Client(enforce_csrf_checks=True, HTTP_HOST=PUBLIC_HOST)
    form = browser.get("/accounts/login/").content.decode()
    token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', form).group(1)

    answer = browser.post(
        "/accounts/login/",
        {"username": "stella", "password": "staging-pass", "csrfmiddlewaretoken": token},
        HTTP_ORIGIN=f"https://{PUBLIC_HOST}",
    )

    assert answer.status_code == 302
