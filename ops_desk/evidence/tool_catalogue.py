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

SSH_TOOL = {
    "name": "ssh",
    "title": "Read-only SSH",
    "description": (
        "Ask a host of this case's environment to run one read-only command, through the "
        "environment's runner. The runner's key is limited by a ForceCommand on the host, so "
        "the host decides which read-only commands it answers. The runner's local policy lists "
        "the hosts it may reach. Secrets in the output are replaced with [REDACTED:...] markers."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "host": {"type": "string", "description": "Host name, such as `web-1`."},
            "command": {
                "type": "string",
                "description": "The read-only command, such as `uptime`.",
            },
        },
        "required": ["host", "command"],
        "additionalProperties": False,
    },
}

FORGEJO_READ_TOOL = {
    "name": "forgejo_read",
    "title": "Read a Forgejo repository",
    "description": (
        "Read a file, or list a directory, in a Forgejo repository of this case's environment, "
        "through the environment's runner. Use it for runbooks and infrastructure code. "
        "Secrets in the output are replaced with [REDACTED:...] markers."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "repository": {"type": "string", "description": "`owner/name`, such as `ops/infra`."},
            "path": {"type": "string", "description": "File or directory. Default: the root."},
            "ref": {"type": "string", "description": "Branch, tag, or commit. Default branch."},
        },
        "required": ["repository"],
        "additionalProperties": False,
    },
}

EVIDENCE_TOOLS: dict[str, dict[str, object]] = {
    str(tool["name"]): tool for tool in (PROMQL_TOOL, SSH_TOOL, FORGEJO_READ_TOOL)
}
