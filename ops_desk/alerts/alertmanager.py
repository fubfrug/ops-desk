"""The Alertmanager adapter: parse a webhook body into normalized alerts.

Alertmanager's webhook format (version 4) is documented at
https://prometheus.io/docs/alerting/latest/configuration/#webhook_config.
"""

from __future__ import annotations

import json

from ops_desk.cases.ingestion import NormalizedAlert

# The label names that hold the fingerprint's host and service parts. Ticket #5 adds
# settings; these move to settings defaults then. Until that, change them only here.
HOST_LABEL_DEFAULT = "host"
SERVICE_LABEL_DEFAULT = "service"

ALERT_NAME_LABEL = "alertname"
SEVERITY_LABEL = "severity"
FIRING = "firing"
KNOWN_STATUSES = {FIRING, "resolved"}


class MalformedPayloadError(ValueError):
    """The body is not an Alertmanager webhook body. The message says what is wrong."""


def parse_webhook(body: bytes) -> list[NormalizedAlert]:
    """Return every alert in the body, in order.

    The whole body is checked before anything is returned, so a caller that stores the
    result stores all of it or none of it.

    Raises:
        MalformedPayloadError: the body is not JSON, or an alert lacks a required field.
    """
    try:
        document = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise MalformedPayloadError("body is not JSON") from error
    if not isinstance(document, dict) or not isinstance(document.get("alerts"), list):
        raise MalformedPayloadError("body has no `alerts` list")
    return [normalize(entry, position) for position, entry in enumerate(document["alerts"])]


def normalize(entry: object, position: int) -> NormalizedAlert:
    """Map one Alertmanager alert to a `NormalizedAlert`."""
    if not isinstance(entry, dict):
        raise MalformedPayloadError(f"alert {position} is not an object")
    status = entry.get("status")
    if status not in KNOWN_STATUSES:
        raise MalformedPayloadError(f"alert {position} has no known `status`")
    labels = string_map(entry.get("labels"), position, "labels")
    annotations = string_map(entry.get("annotations", {}), position, "annotations")
    alert_name = labels.get(ALERT_NAME_LABEL, "")
    if not alert_name:
        raise MalformedPayloadError(f"alert {position} has no `{ALERT_NAME_LABEL}` label")
    return NormalizedAlert(
        alert_name=alert_name,
        host=labels.get(HOST_LABEL_DEFAULT, ""),
        service=labels.get(SERVICE_LABEL_DEFAULT, ""),
        severity=labels.get(SEVERITY_LABEL, ""),
        title=annotations.get("summary") or alert_name,
        firing=status == FIRING,
    )


def string_map(value: object, position: int, field: str) -> dict[str, str]:
    """Return `value` if it maps strings to strings, as Alertmanager labels do."""
    if not isinstance(value, dict):
        raise MalformedPayloadError(f"alert {position} has no `{field}` object")
    if not all(isinstance(item, str) for pair in value.items() for item in pair):
        raise MalformedPayloadError(f"alert {position} `{field}` holds a non-string")
    return value
