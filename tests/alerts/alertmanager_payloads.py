"""Alertmanager webhook bodies, and a helper that posts one to the webhook."""

from __future__ import annotations

import hashlib
import json

from django.http import HttpResponse
from django.test import Client

WEBHOOK_URL = "/hooks/alertmanager/"


def alertmanager_alert(
    alert_name: str = "DiskFull",
    host: str = "web-1",
    service: str = "postgres",
    severity: str = "page",
    status: str = "firing",
    starts_at: str = "2026-11-22T10:00:00Z",
    runbook_url: str | None = None,
) -> dict[str, object]:
    """One alert in Alertmanager's webhook format.

    `host` and `service` go in the labels that the `alert_host_label` and
    `alert_service_label` settings name by default. Like Alertmanager, the `fingerprint`
    is a hash of the labels, so alerts with different labels have different fingerprints.
    `runbook_url`, if given, goes in the annotation of the same name.
    """
    labels = {
        "alertname": alert_name,
        "instance": host,
        "service": service,
        "severity": severity,
    }
    annotations = {"summary": f"{alert_name} on {host}"}
    if runbook_url is not None:
        annotations["runbook_url"] = runbook_url
    return {
        "status": status,
        "labels": labels,
        "annotations": annotations,
        "startsAt": starts_at,
        "endsAt": "0001-01-01T00:00:00Z",
        "generatorURL": "http://prometheus/graph",
        "fingerprint": hashlib.sha256(json.dumps(labels, sort_keys=True).encode()).hexdigest()[:16],
    }


def webhook_body(*alerts: dict[str, object]) -> dict[str, object]:
    """An Alertmanager webhook body (version 4) that carries `alerts`."""
    return {
        "version": "4",
        "groupKey": '{}:{alertname="DiskFull"}',
        "truncatedAlerts": 0,
        "status": "firing",
        "receiver": "ops-desk",
        "groupLabels": {},
        "commonLabels": {},
        "commonAnnotations": {},
        "externalURL": "http://alertmanager",
        "alerts": list(alerts),
    }


def open_alert(client: Client, token: str, **labels: str) -> int:
    """Open one alert through the webhook and return its ID. `labels` go to `alert`."""
    response = post_webhook(client, webhook_body(alertmanager_alert(**labels)), token)
    assert response.status_code == 200
    return response.json()["opened"][0]


def post_webhook(client: Client, body: object, token: str | None) -> HttpResponse:
    headers = {} if token is None else {"Authorization": f"Bearer {token}"}
    return client.post(
        WEBHOOK_URL,
        data=json.dumps(body),
        content_type="application/json",
        headers=headers,
    )
