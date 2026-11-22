"""The MCP endpoint for one case: `POST /mcp/cases/<id>/`, JSON-RPC 2.0 over HTTP.

It implements the subset of MCP's Streamable HTTP transport that tools need, in stateless
mode: each POST carries one JSON-RPC message and gets one JSON answer, with no SSE stream and
no session ID. The case is in the URL, so every tool call is scoped to that case and its
environment, and a caller who may not read the case gets 404 before any method runs.

Identity today is a logged-in user. Ticket #11 adds agent session bearer tokens here.
"""

from __future__ import annotations

import json
from importlib.metadata import PackageNotFoundError, version

from asgiref.sync import sync_to_async
from django.contrib.auth.decorators import login_not_required
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from django.views.decorators.http import require_POST

from ops_desk.cases.models import Case
from ops_desk.cases.scoped_reads import case_in_scope
from ops_desk.evidence.models import ToolCallStatus
from ops_desk.evidence.tool_catalogue import EVIDENCE_TOOLS
from ops_desk.evidence.tool_runs import run_tool_on_case
from ops_desk.tenancy.identity import Identity, UserIdentity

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


@login_not_required
@require_POST
async def case_mcp_endpoint(request: HttpRequest, case_id: int) -> HttpResponse:
    user = await request.auser()
    if not user.is_authenticated:
        return JsonResponse({"error": "login required"}, status=401)
    identity = UserIdentity(user)
    try:
        case = await sync_to_async(case_in_scope)(identity, case_id)
    except Http404:
        return JsonResponse({"error": "not found"}, status=404)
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
            return {"tools": list(EVIDENCE_TOOLS.values())}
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


def core_version() -> str:
    try:
        return version("ops-desk")
    except PackageNotFoundError:
        return "unknown"


async def call_tool(params: dict[str, object], identity: Identity, case: Case) -> dict[str, object]:
    name = params.get("name")
    arguments = params.get("arguments") or {}
    if name not in EVIDENCE_TOOLS:
        raise JsonRpcError(INVALID_PARAMS, f"unknown tool {name!r}")
    if not isinstance(arguments, dict):
        raise JsonRpcError(INVALID_PARAMS, "arguments must be an object")
    tool_call = await run_tool_on_case(identity, case, str(name), arguments)
    return {
        "content": [{"type": "text", "text": text_for_agent(tool_call.status, tool_call.output)}],
        "isError": tool_call.status != ToolCallStatus.COMPLETED,
    }


def text_for_agent(status: str, output: str) -> str:
    if status == ToolCallStatus.REFUSED:
        return f"The runner refused this call: {output}"
    if status == ToolCallStatus.FAILED:
        return f"The call failed: {output}"
    if status == ToolCallStatus.TIMED_OUT:
        return f"The call timed out: {output}. A late answer will appear on the case."
    return output
