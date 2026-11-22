"""The tool names the core forwards and the runner answers. Both ends must agree on each one.

The core's MCP catalogue offers these names to agents, and the runner's toolbox dispatches on
them. A runner refuses a call whose name it does not know.
"""

from __future__ import annotations

PROMQL_TOOL = "promql"
SSH_TOOL = "ssh"
FORGEJO_READ_TOOL = "forgejo_read"
OPEN_RUNBOOK_PR_TOOL = "open_runbook_pr"
PR_STATE_TOOL = "forgejo_pr_state"
