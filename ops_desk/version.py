"""The running core's version, as `/health/` and the MCP endpoint report it.

The release workflow bakes the image tag into `OPS_DESK_VERSION` (docker/core.Dockerfile).
The images do not install the project as a package, so outside an image the version falls
back to the package metadata, and then to "unknown".
"""

from __future__ import annotations

import os
from functools import cache
from importlib.metadata import PackageNotFoundError, version

VERSION_VARIABLE = "OPS_DESK_VERSION"


def core_version() -> str:
    return os.environ.get(VERSION_VARIABLE) or package_version()


# The installed package cannot change while the process runs, so read the metadata once.
@cache
def package_version() -> str:
    try:
        return version("ops-desk")
    except PackageNotFoundError:
        return "unknown"
