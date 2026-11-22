"""The ops-desk runner: the deployable inside the operated environment that holds every credential.

It must never import the core (`ops_desk`). import-linter enforces that. See ADR 0004.
"""

from __future__ import annotations

import os

# The runner's software version, reported in its hello and shown on the runner page. The
# release workflow bakes the image tag into `OPS_DESK_VERSION` (docker/runner.Dockerfile).
# The core reads the same variable in `ops_desk.version`; the runner cannot import the core.
RUNNER_VERSION = os.environ.get("OPS_DESK_VERSION") or "0.1.0"
