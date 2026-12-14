"""The Alertmanager adapter: parse a webhook body into normalized events.

Each Alertmanager alert in the body arrives as one event (ADR 0024).

Alertmanager's webhook format (version 4) is documented at
https://prometheus.io/docs/alerting/latest/configuration/#webhook_config.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime

from ops_desk.alerts.ingestion import NormalizedEvent

ALERT_NAME_LABEL = "alertname"
SEVERITY_LABEL = "severity"
FIRING = "firing"
KNOWN_STATUSES = {FIRING, "resolved"}


class MalformedPayloadError(ValueError):
    """The body is not an Alertmanager webhook body. The message says what is wrong."""


@dataclass(frozen=True)
class FingerprintLabels:
    """The label names that hold the fingerprint's host and service parts.

    They come from the `alert_host_label` and `alert_service_label` settings of the alert
    source's environment.
    """

    host: str
    service: str


def parse_webhook(body: bytes, labels: FingerprintLabels) -> list[NormalizedEvent]:
    """Return an event for every alert in the body, in order.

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
    alerts = enumerate(document["alerts"])
    return [normalize(entry, position, labels) for position, entry in alerts]


def normalize(
    entry: object, position: int, fingerprint_labels: FingerprintLabels
) -> NormalizedEvent:
    """Map one Alertmanager alert to a `NormalizedEvent`."""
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
    return NormalizedEvent(
        alert_name=alert_name,
        host=labels.get(fingerprint_labels.host, ""),
        service=labels.get(fingerprint_labels.service, ""),
        severity=labels.get(SEVERITY_LABEL, ""),
        title=annotations.get("summary") or alert_name,
        firing=status == FIRING,
        source_alert_id=required_string(entry, position, "fingerprint"),
        starts_at=start_time(entry, position),
        runbook_url=annotations.get("runbook_url", ""),
    )


def required_string(entry: dict[str, object], position: int, field: str) -> str:
    value = entry.get(field)
    if not isinstance(value, str) or not value:
        raise MalformedPayloadError(f"alert {position} has no `{field}`")
    return value


def start_time(entry: dict[str, object], position: int) -> datetime:
    """Parse `startsAt`. Python keeps microseconds, so nanosecond digits are dropped."""
    text = required_string(entry, position, "startsAt")
    try:
        starts_at = datetime.fromisoformat(text)
    except ValueError as error:
        raise MalformedPayloadError(f"alert {position} `startsAt` is not a time") from error
    if starts_at.tzinfo is None:
        raise MalformedPayloadError(f"alert {position} `startsAt` has no time zone")
    return starts_at


def string_map(value: object, position: int, field: str) -> dict[str, str]:
    """Return `value` if it maps strings to strings, as Alertmanager labels do."""
    if not isinstance(value, dict):
        raise MalformedPayloadError(f"alert {position} has no `{field}` object")
    if not all(isinstance(item, str) for pair in value.items() for item in pair):
        raise MalformedPayloadError(f"alert {position} `{field}` holds a non-string")
    return value
