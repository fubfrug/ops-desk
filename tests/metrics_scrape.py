"""Scrape the core's Prometheus endpoint in tests and read the samples back."""

from __future__ import annotations

from django.test import Client

METRICS_URL = "/metrics/"
TEST_METRICS_TOKEN = "test-metrics-token"


def scrape(client: Client) -> dict[str, float]:
    """Scrape the endpoint with the test token. Map each series, labels included, to its value.

    A series reads as Prometheus writes it: `name{label="value",...}`.
    """
    response = client.get(METRICS_URL, headers={"Authorization": f"Bearer {TEST_METRICS_TOKEN}"})
    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/plain; version=0.0.4")
    samples = {}
    for line in response.content.decode().splitlines():
        if not line or line.startswith("#"):
            continue
        series, value = line.rsplit(" ", 1)
        samples[series] = float(value)
    return samples
