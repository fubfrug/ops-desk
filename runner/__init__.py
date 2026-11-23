"""The ops-desk runner: the deployable inside the operated environment that holds every credential.

It must never import the core (`ops_desk`). import-linter enforces that. See ADR 0004.
"""

from __future__ import annotations

import os
from importlib.metadata import PackageNotFoundError, version


def package_version() -> str:
    try:
        return version("ops-desk")
    except PackageNotFoundError:
        return "unknown"


# The runner's software version, reported in its hello and shown on the runner page. The
# release workflow bakes the image tag into `OPS_DESK_VERSION` (docker/runner.Dockerfile).
# Outside an image it falls back to the package metadata, then to "unknown", the same order
# as `ops_desk.version`. The runner cannot import the core, so it repeats the lookup.
RUNNER_VERSION = os.environ.get("OPS_DESK_VERSION") or package_version()
