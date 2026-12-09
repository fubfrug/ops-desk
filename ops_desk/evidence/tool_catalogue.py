"""The tools the core offers over MCP, as MCP tool definitions.

Each tool name is also the runner tool name the call is forwarded as. The runner checks the
arguments again and its local policy has the final say (ADR 0004).
"""

from __future__ import annotations

from runner_protocol.tool_names import (
    FORGEJO_READ_TOOL,
    OPEN_RUNBOOK_PR_TOOL,
    PROMQL_TOOL,
    SSH_TOOL,
)

PROMQL_ENTRY = {
    "name": PROMQL_TOOL,
    "title": "PromQL query",
    "description": (
        "Run a read-only PromQL query against the Prometheus of this alert's environment, "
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

SSH_ENTRY = {
    "name": SSH_TOOL,
    "title": "Read-only SSH",
    "description": (
        "Ask a host of this alert's environment to run one read-only command, through the "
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

FORGEJO_READ_ENTRY = {
    "name": FORGEJO_READ_TOOL,
    "title": "Read a Forgejo repository",
    "description": (
        "Read a file, or list a directory, in a Forgejo repository of this alert's environment, "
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

OPEN_RUNBOOK_PR_ENTRY = {
    "name": OPEN_RUNBOOK_PR_TOOL,
    "title": "Open a draft runbook PR",
    "description": (
        "Use only when the alert has no runbook and no draft runbook exists. Opens a pull "
        "request that adds one new Markdown runbook to the infrastructure repository, "
        "through the environment's runner. It cannot change existing files. The alert links "
        "the draft at once, labeled 'draft, unreviewed'. Only the operator merges it."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "repository": {"type": "string", "description": "`owner/name`, such as `ops/infra`."},
            "path": {
                "type": "string",
                "description": "New file path ending in `.md`, such as `runbooks/high-load.md`.",
            },
            "title": {"type": "string", "description": "Commit message and PR title."},
            "content": {"type": "string", "description": "The runbook, in Markdown."},
            "description": {"type": "string", "description": "The PR body. Default: empty."},
        },
        "required": ["repository", "path", "title", "content"],
        "additionalProperties": False,
    },
}

EVIDENCE_TOOLS: dict[str, dict[str, object]] = {
    str(tool["name"]): tool for tool in (PROMQL_ENTRY, SSH_ENTRY, FORGEJO_READ_ENTRY)
}

# Every tool on an alert's MCP endpoint: the read-only evidence tools and the one write, the
# draft runbook PR.
ALERT_TOOLS: dict[str, dict[str, object]] = EVIDENCE_TOOLS | {
    OPEN_RUNBOOK_PR_TOOL: OPEN_RUNBOOK_PR_ENTRY
}
