"""The evidence tools the core offers over MCP, as MCP tool definitions.

Each tool name is also the runner tool name the call is forwarded as. The runner checks the
arguments again and its local policy has the final say (ADR 0004).
"""

from __future__ import annotations

PROMQL_TOOL = {
    "name": "promql",
    "title": "PromQL query",
    "description": (
        "Run a read-only PromQL query against the Prometheus of this case's environment, "
        "through the environment's runner. Give `time` for an instant query, or `start`, "
        "`end`, and `step` together for a range query. Secrets in the output are replaced "
        "with [REDACTED:...] markers."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "The PromQL expression."},
            "time": {"type": "string", "description": "RFC 3339 or Unix time. Default: now."},
            "start": {"type": "string", "description": "Range start, RFC 3339 or Unix time."},
            "end": {"type": "string", "description": "Range end, RFC 3339 or Unix time."},
            "step": {"type": "string", "description": "Range step, such as `60s`."},
            "endpoint": {
                "type": "string",
                "description": "Prometheus base URL. Default: the runner's configured one.",
            },
        },
        "required": ["query"],
        "additionalProperties": False,
    },
}

EVIDENCE_TOOLS: dict[str, dict[str, object]] = {str(tool["name"]): tool for tool in (PROMQL_TOOL,)}
