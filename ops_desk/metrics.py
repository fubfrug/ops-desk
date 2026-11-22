"""The Prometheus endpoint the operator's monitoring scrapes to alert on ops-desk itself (ADR 0016).

It exports core health, the chat app connection state, and each runner's connection state
and protocol version. Every value is read from the database at scrape time, because the bot
and the job worker run in other processes.

The endpoint is off until `METRICS_TOKEN` is set. Prometheus then sends the token as a
bearer token.
"""

from __future__ import annotations

import hmac
import logging

from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.db import DatabaseError, connection
from django.http import Http404, HttpRequest, HttpResponse

from ops_desk import clock
from ops_desk.audit.log import client_address
from ops_desk.bearer_auth import bearer_token
from ops_desk.messaging.models import ChatConnection
from ops_desk.prometheus_text import CONTENT_TYPE, Gauge, render
from ops_desk.runners.models import Runner, RunnerState
from ops_desk.tenancy.identity import SystemTimer
from ops_desk.tenancy.scoping import scoped

logger = logging.getLogger(__name__)

# The scrape reads every environment's runners, as a sweeping system job does.
SCRAPER = SystemTimer("metrics")


@login_not_required
def metrics(request: HttpRequest) -> HttpResponse:
    if not settings.METRICS_TOKEN:
        raise Http404("metrics are off")
    if not offered_token_matches(request):
        address = client_address(request)
        logger.warning(f"Refused metrics scrape from {address}: missing or wrong token")
        return HttpResponse("invalid token\n", status=401, content_type="text/plain")
    return HttpResponse(render(collect()), content_type=CONTENT_TYPE)


def offered_token_matches(request: HttpRequest) -> bool:
    return hmac.compare_digest(bearer_token(request).encode(), settings.METRICS_TOKEN.encode())


def collect() -> list[Gauge]:
    """Every gauge. Without the database, only the core and database gauges are known."""
    up = Gauge("ops_desk_up", "1 while the ops-desk core answers scrapes.")
    up.add(1)
    database_up = Gauge("ops_desk_database_up", "1 if the core can query its Postgres.")
    if not database_answers():
        database_up.add(0)
        return [up, database_up]
    database_up.add(1)
    return [up, database_up, *chat_gauges(), *runner_gauges()]


def database_answers() -> bool:
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except DatabaseError as error:
        logger.error(f"Metrics scrape could not query the database: {error}")
        return False
    return True


def runner_gauges() -> list[Gauge]:
    """Connection state and protocol version for each runner that is not revoked."""
    connected = Gauge("ops_desk_runner_connected", "1 if the runner is online now, 0 if it is not.")
    protocol = Gauge(
        "ops_desk_runner_protocol_version", "The protocol version the runner last connected with."
    )
    now = clock.now()
    runners = scoped(Runner.objects.filter(revoked_at__isnull=True), SCRAPER)
    for runner in runners.select_related("environment").order_by("pk"):
        labels = {
            "environment": runner.environment.slug,
            "runner": runner.name,
            "runner_id": str(runner.pk),
        }
        connected.add(1 if runner.state(now) == RunnerState.ONLINE else 0, **labels)
        if runner.protocol_version is not None:
            protocol.add(runner.protocol_version, **labels)
    return [connected, protocol]


def chat_gauges() -> list[Gauge]:
    """Whether the core last reached each chat app. A provider never checked has no sample."""
    connected = Gauge(
        "ops_desk_chat_connected", "1 if the last poll or post reached the chat app, 0 if not."
    )
    last_connected = Gauge(
        "ops_desk_chat_last_connected_timestamp_seconds",
        "Unix time of the last poll or post that reached the chat app.",
    )
    for state in ChatConnection.objects.order_by("provider"):
        connected.add(1 if state.connected else 0, provider=state.provider)
        if state.last_connected_at is not None:
            last_connected.add(state.last_connected_at.timestamp(), provider=state.provider)
    return [connected, last_connected]
