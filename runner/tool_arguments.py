"""Checks every evidence tool applies to the arguments the core sends.

The core checks arguments against each tool's input schema too, but the runner trusts nothing
from the core (ADR 0004), so each tool checks its own arguments again here.
"""

from __future__ import annotations


class ToolArgumentError(ValueError):
    """The tool call's arguments are missing, unknown, or the wrong type."""


def check_argument_names(tool: str, arguments: dict[str, object], known: frozenset[str]) -> None:
    unknown = set(arguments) - known
    if unknown:
        raise ToolArgumentError(f"{tool} does not take arguments {sorted(unknown)}")


def check_all_strings(tool: str, arguments: dict[str, object]) -> None:
    if not all(isinstance(value, str) for value in arguments.values()):
        raise ToolArgumentError(f"every {tool} argument must be a string")


def required_string(tool: str, arguments: dict[str, object], name: str) -> str:
    value = arguments.get(name)
    if not isinstance(value, str) or not value:
        raise ToolArgumentError(f"{tool} needs a non-empty string argument {name!r}")
    return value
