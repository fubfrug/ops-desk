"""The ops-desk runner: the deployable inside the operated environment that holds every credential.

It must never import the core (`ops_desk`). import-linter enforces that. See ADR 0004.
"""

from __future__ import annotations

# The runner's software version, reported in its hello and shown on the runner page.
RUNNER_VERSION = "0.1.0"
