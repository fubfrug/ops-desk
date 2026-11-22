"""Write gauges in the Prometheus text exposition format, version 0.0.4.

The core exports a handful of gauges read from the database at scrape time, so it writes
the format itself instead of keeping a `prometheus_client` registry (ADR 0016).
"""

from __future__ import annotations

from dataclasses import dataclass, field

CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"


@dataclass
class Gauge:
    """One gauge and its samples. Each sample is a label set and a value."""

    name: str
    help: str
    samples: list[tuple[dict[str, str], float]] = field(default_factory=list)

    def add(self, value: float, **labels: str) -> None:
        self.samples.append((labels, value))


def render(gauges: list[Gauge]) -> str:
    """The exposition text for `gauges`. A gauge with no samples still gets its HELP line."""
    lines = []
    for gauge in gauges:
        lines.append(f"# HELP {gauge.name} {gauge.help}")
        lines.append(f"# TYPE {gauge.name} gauge")
        lines.extend(
            f"{gauge.name}{label_text(labels)} {value_text(value)}"
            for labels, value in gauge.samples
        )
    return "\n".join(lines) + "\n"


def value_text(value: float) -> str:
    """Whole numbers print without a decimal point, so a Unix timestamp keeps every digit."""
    if float(value).is_integer():
        return str(int(value))
    return repr(float(value))


def label_text(labels: dict[str, str]) -> str:
    if not labels:
        return ""
    pairs = ",".join(f'{name}="{escape(value)}"' for name, value in labels.items())
    return f"{{{pairs}}}"


def escape(value: str) -> str:
    """Escape a label value as the format requires: backslash, double quote, and newline."""
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
