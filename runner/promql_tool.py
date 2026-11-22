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
from runner.tool_arguments import (
    ToolArgumentError,
    check_all_strings,
    check_argument_names,
    required_string,
)
from runner_protocol.tool_names import PROMQL_TOOL

PROMETHEUS_CREDENTIAL = "prometheus"
INSTANT_QUERY_PATH = "/api/v1/query"
RANGE_QUERY_PATH = "/api/v1/query_range"
RANGE_ARGUMENTS = ("start", "end", "step")
KNOWN_ARGUMENTS = frozenset({"query", "time", "endpoint", *RANGE_ARGUMENTS})


def promql_request(arguments: dict[str, object], credential: HeldCredential) -> PromqlRequest:
    """Raises: ToolArgumentError: the arguments do not describe one valid query."""
    check_argument_names(PROMQL_TOOL, arguments, KNOWN_ARGUMENTS)
    required_string(PROMQL_TOOL, arguments, "query")
    check_all_strings(PROMQL_TOOL, arguments)
    parameters = {name: value for name, value in arguments.items() if name != "endpoint"}
    endpoint = str(arguments.get("endpoint") or credential.endpoint)
    return PromqlRequest(endpoint, query_path(parameters), parameters, credential)


def query_path(parameters: dict[str, object]) -> str:
    """The range API when all range arguments are present, else the instant API."""
    given = [name for name in RANGE_ARGUMENTS if name in parameters]
    if not given:
        return INSTANT_QUERY_PATH
    if len(given) < len(RANGE_ARGUMENTS) or "time" in parameters:
        raise ToolArgumentError("a range query needs start, end, and step, and no time")
    return RANGE_QUERY_PATH
