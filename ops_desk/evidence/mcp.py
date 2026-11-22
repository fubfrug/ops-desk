"""The MCP endpoint for one case: `POST /mcp/cases/<id>/`, JSON-RPC 2.0 over HTTP.

It implements the subset of MCP's Streamable HTTP transport that tools need, in stateless
mode: each POST carries one JSON-RPC message and gets one JSON answer, with no SSE stream and
no session ID. The case is in the URL, so every tool call is scoped to that case and its
environment, and a caller who may not read the case gets 404 before any method runs.

Two kinds of caller may use it. An agent session sends its session token as a bearer token;
the token reaches only its own case, works only while the session runs, and needs no CSRF
token, because a browser never sends it on its own. A logged-in user keeps Django's CSRF
check, which this view runs by hand, since the view as a whole is CSRF-exempt.
"""

from __future__ import annotations

import json
import logging
from functools import cache
from importlib.metadata import PackageNotFoundError, version

from asgiref.sync import sync_to_async
from django.contrib.auth.decorators import login_not_required
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from django.middleware.csrf import CsrfViewMiddleware
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from ops_desk.agents.identity import AgentSessionIdentity
from ops_desk.agents.models import AgentSession, SessionScope
from ops_desk.audit.log import audit_refused_request
from ops_desk.bearer_auth import bearer_token
from ops_desk.cases.models import Case
from ops_desk.cases.scoped_reads import case_in_scope
from ops_desk.evidence.models import ToolCallStatus
from ops_desk.evidence.tool_catalogue import CASE_TOOLS
from ops_desk.evidence.tool_runs import run_tool_on_case
from ops_desk.runbooks.drafts import live_draft, record_dead_link_behind
from ops_desk.runbooks.models import RunbookDraft
from ops_desk.tenancy.identity import Identity, UserIdentity
from ops_desk.tenancy.models import may_write
from runner_protocol.tool_names import OPEN_RUNBOOK_PR_TOOL

logger = logging.getLogger(__name__)

# MCP protocol revisions this endpoint speaks, newest first.
SUPPORTED_MCP_VERSIONS = ("2025-06-18", "2025-03-26")

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602


class JsonRpcError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class CallerRefusedError(Exception):
    """The request proved no identity that may use this endpoint."""


@csrf_exempt
@login_not_required
@require_POST
async def case_mcp_endpoint(request: HttpRequest, case_id: int) -> HttpResponse:
    try:
        identity = await caller_identity(request, case_id)
        case = await sync_to_async(case_in_scope)(identity, case_id)
    except CallerRefusedError as error:
        return JsonResponse({"error": str(error)}, status=401)
    except Http404:
        return JsonResponse({"error": "not found"}, status=404)
    if not isinstance(identity, AgentSessionIdentity):
        refusal = csrf_refusal(request)
        if refusal is not None:
            return refusal
    return await answer(request, identity, case)


async def caller_identity(request: HttpRequest, case_id: int) -> Identity:
    """The agent session that owns the bearer token, or else the logged-in user.

    Raises:
        CallerRefusedError: the token is not a running session's, or nobody is logged in.
        Http404: the token belongs to a session on another case.
    """
    token = bearer_token(request)
    if token:
        session = await sync_to_async(AgentSession.authenticate)(token)
        if session is None:
            await sync_to_async(refuse_token)(request)
            raise CallerRefusedError("invalid or expired session token")
        if session.case_id != case_id:
            raise Http404("not found")
        return AgentSessionIdentity(session)
    user = await request.auser()
    if not user.is_authenticated:
        raise CallerRefusedError("login required")
    return UserIdentity(user)


def refuse_token(request: HttpRequest) -> None:
    """Log and audit a refused session token, without the token."""
    audit_refused_request(request, "agent_session.auth_refused", "invalid or expired session token")


def csrf_refusal(request: HttpRequest) -> HttpResponse | None:
    """Run Django's CSRF check for a session login. Returns the 403 answer, or None.

    The check is given a plain callback: given this view, it would see `csrf_exempt` and
    skip itself.
    """
    middleware = CsrfViewMiddleware(lambda _request: HttpResponse())
    return middleware.process_view(request, csrf_checked_view, (), {})


def csrf_checked_view(request: HttpRequest) -> HttpResponse:
    """A stand-in view, not exempt from CSRF, for `csrf_refusal`. It never runs."""
    raise NotImplementedError


async def answer(request: HttpRequest, identity: Identity, case: Case) -> HttpResponse:
    try:
        message = parse_message(request.body)
    except JsonRpcError as error:
        return error_response(None, error)
    if "id" not in message:
        return HttpResponse(status=202)  # A notification, such as `notifications/initialized`.
    try:
        result = await handle(message, identity, case)
    except JsonRpcError as error:
        return error_response(message["id"], error)
    return JsonResponse({"jsonrpc": "2.0", "id": message["id"], "result": result})


def parse_message(body: bytes) -> dict[str, object]:
    try:
        message = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise JsonRpcError(PARSE_ERROR, "body is not JSON") from error
    if not isinstance(message, dict) or not isinstance(message.get("method"), str):
        raise JsonRpcError(INVALID_REQUEST, "expected one JSON-RPC request object")
    return message


def error_response(message_id: object, error: JsonRpcError) -> JsonResponse:
    body = {"code": error.code, "message": error.message}
    return JsonResponse({"jsonrpc": "2.0", "id": message_id, "error": body})


async def handle(message: dict[str, object], identity: Identity, case: Case) -> dict[str, object]:
    params = message.get("params") or {}
    if not isinstance(params, dict):
        raise JsonRpcError(INVALID_PARAMS, "params must be an object")
    match message["method"]:
        case "initialize":
            return initialize_result(params)
        case "ping":
            return {}
        case "tools/list":
            return {"tools": list(CASE_TOOLS.values())}
        case "tools/call":
            return await call_tool(params, identity, case)
    raise JsonRpcError(METHOD_NOT_FOUND, f"unknown method {message['method']!r}")


def initialize_result(params: dict[str, object]) -> dict[str, object]:
    requested = params.get("protocolVersion")
    agreed = requested if requested in SUPPORTED_MCP_VERSIONS else SUPPORTED_MCP_VERSIONS[0]
    return {
        "protocolVersion": agreed,
        "capabilities": {"tools": {"listChanged": False}},
        "serverInfo": {"name": "ops-desk", "version": core_version()},
    }


# The installed version cannot change while the process runs, so read the metadata once.
@cache
def core_version() -> str:
    try:
        return version("ops-desk")
    except PackageNotFoundError:
        return "unknown"


async def call_tool(params: dict[str, object], identity: Identity, case: Case) -> dict[str, object]:
    name = params.get("name")
    arguments = params.get("arguments") or {}
    if name not in CASE_TOOLS:
        raise JsonRpcError(INVALID_PARAMS, f"unknown tool {name!r}")
    if not isinstance(arguments, dict):
        raise JsonRpcError(INVALID_PARAMS, "arguments must be an object")
    if not await sync_to_async(may_call)(identity, str(name), case):
        raise JsonRpcError(INVALID_REQUEST, f"this session may not call {name}")
    if name == OPEN_RUNBOOK_PR_TOOL:
        draft = await sync_to_async(live_draft)(case)
        if draft is not None:
            return await answer_with_existing_draft(identity, case, draft)
    tool_call = await run_tool_on_case(identity, case, str(name), arguments)
    text = text_for_agent(tool_call.status, tool_call.output)
    return tool_answer(text, tool_call.status != ToolCallStatus.COMPLETED)


async def answer_with_existing_draft(
    identity: Identity, case: Case, draft: RunbookDraft
) -> dict[str, object]:
    """Open no second PR for the alert, but record a dead annotation against `draft`.

    One PR per alert stays the rule. A case whose own `runbook_url` is dead still needs the
    existing draft to replace that link, so the agent's call records it (ADR 0020).
    """
    exists = f"A draft runbook already exists: {draft.draft_url}"
    if not await sync_to_async(record_dead_link_behind)(identity, case, draft):
        return tool_answer(exists, True)
    recorded = f"{exists}. Recorded {case.runbook_url} as dead; the case now links this draft."
    return tool_answer(recorded, False)


def tool_answer(text: str, is_error: bool) -> dict[str, object]:
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def may_call(identity: Identity, tool: str, case: Case) -> bool:
    """An agent session needs the tool's scope. A user needs a writing role in the case's
    environment to call an evidence tool, so a viewer cannot run tools (ADR 0014).

    Only an agent drafts runbooks, so a user may not call `open_runbook_pr`.
    """
    opens_pr = tool == OPEN_RUNBOOK_PR_TOOL
    if isinstance(identity, UserIdentity):
        return not opens_pr and may_write(identity.user, case.environment_id)
    if not isinstance(identity, AgentSessionIdentity):
        return False
    needed = SessionScope.OPEN_RUNBOOK_PR if opens_pr else SessionScope.CALL_EVIDENCE_TOOLS
    return needed in identity.session.scopes


def text_for_agent(status: str, output: str) -> str:
    if status == ToolCallStatus.REFUSED:
        return f"The runner refused this call: {output}"
    if status == ToolCallStatus.FAILED:
        return f"The call failed: {output}"
    if status == ToolCallStatus.TIMED_OUT:
        return f"The call timed out: {output}. A late answer will appear on the case."
    return output
