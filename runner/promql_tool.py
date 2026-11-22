"""The `promql` tool's arguments, checked and turned into one Prometheus API request.

Arguments, all strings:

- `query` (required): the PromQL expression.
- `time`: evaluation time for an instant query (RFC 3339 or Unix seconds).
- `start`, `end`, `step`: give all three for a range query instead.
- `endpoint`: the Prometheus base URL. Defaults to the held credential's endpoint. The local
  policy decides whether the credential may reach it.
"""

from __future__ import annotations

from runner.evidence_backends import PromqlRequest
from runner.held_credentials import HeldCredential

PROMQL_TOOL = "promql"
PROMETHEUS_CREDENTIAL = "prometheus"
INSTANT_QUERY_PATH = "/api/v1/query"
RANGE_QUERY_PATH = "/api/v1/query_range"
RANGE_ARGUMENTS = ("start", "end", "step")
KNOWN_ARGUMENTS = frozenset({"query", "time", "endpoint", *RANGE_ARGUMENTS})


class ToolArgumentError(ValueError):
    """The tool call's arguments are missing, unknown, or the wrong type."""


def promql_request(arguments: dict[str, object], credential: HeldCredential) -> PromqlRequest:
    """Raises: ToolArgumentError: the arguments do not describe one valid query."""
    check_argument_names(arguments)
    if not isinstance(arguments.get("query"), str) or not arguments["query"]:
        raise ToolArgumentError("promql needs a non-empty string argument 'query'")
    if not all(isinstance(value, str) for value in arguments.values()):
        raise ToolArgumentError("every promql argument must be a string")
    parameters = {name: value for name, value in arguments.items() if name != "endpoint"}
    endpoint = str(arguments.get("endpoint") or credential.endpoint)
    return PromqlRequest(endpoint, query_path(parameters), parameters, credential)


def check_argument_names(arguments: dict[str, object]) -> None:
    unknown = set(arguments) - KNOWN_ARGUMENTS
    if unknown:
        raise ToolArgumentError(f"promql does not take arguments {sorted(unknown)}")


def query_path(parameters: dict[str, object]) -> str:
    """The range API when all range arguments are present, else the instant API."""
    given = [name for name in RANGE_ARGUMENTS if name in parameters]
    if not given:
        return INSTANT_QUERY_PATH
    if len(given) < len(RANGE_ARGUMENTS) or "time" in parameters:
        raise ToolArgumentError("a range query needs start, end, and step, and no time")
    return RANGE_QUERY_PATH
