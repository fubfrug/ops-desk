"""The core's protocol version window: the current version and the two before it (ADR 0004)."""

from __future__ import annotations

from dataclasses import dataclass

VERSIONS_SUPPORTED_BEHIND = 2


@dataclass(frozen=True)
class VersionVerdict:
    """`accepted` with an optional `warning`, or refused with a `reason`."""

    accepted: bool
    warning: str | None = None
    reason: str | None = None


def judge_version(runner_version: int, current_version: int) -> VersionVerdict:
    oldest = current_version - VERSIONS_SUPPORTED_BEHIND
    supported = f"the core supports protocol {oldest} to {current_version}"
    if runner_version > current_version:
        return VersionVerdict(
            accepted=False,
            reason=f"runner protocol {runner_version} is newer than {supported}; upgrade the core",
        )
    if runner_version < oldest:
        return VersionVerdict(
            accepted=False,
            reason=f"runner protocol {runner_version} is no longer supported; "
            f"{supported}; upgrade the runner",
        )
    if runner_version < current_version:
        return VersionVerdict(
            accepted=True,
            warning=f"runner speaks protocol {runner_version}, the core's current is "
            f"{current_version}; upgrade the runner before support ends",
        )
    return VersionVerdict(accepted=True)
