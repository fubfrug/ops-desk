"""Every read of an environment-owned record goes through the scoping layer (ADR 0008).

This test reads the core's source. It fails on a `Model.objects` query of an
environment-owned model unless the query sits inside `scoped(...)`, `get_in_scope(...)`, or
`within(...)`, ends in a write, or sits in a function on the short list of exemptions below.
"""

from __future__ import annotations

import ast
from pathlib import Path

from django.apps import apps

from ops_desk.tenancy.models import Environment

CORE_ROOT = Path(__file__).resolve().parents[2] / "ops_desk"

SCOPING_CALLS = {"scoped", "get_in_scope", "within"}

# A query that ends in one of these writes rows it names. It reads nothing back to a caller.
WRITE_METHODS = {"create", "bulk_create", "update", "update_or_create", "delete"}

# (file, function): why the function may read without an identity.
EXEMPT_FUNCTIONS = {
    ("alerts/models.py", "authenticate"): "an alert source proves its identity here (ADR 0008)",
    ("cases/ingestion.py", "*"): "the alert source write path is exempt (ADR 0008)",
    ("runners/gateway.py", "*"): "a runner proves its identity on hello",
    ("runners/enrollment.py", "*"): "a one-time token proves an enrollment request",
    ("tenancy/models.py", "*"): "role lookups are part of the identity layer",
    ("tenancy/identity.py", "*"): "identities define what the scoping layer allows",
    ("runners/identity.py", "*"): "identities define what the scoping layer allows",
    ("agents/identity.py", "*"): "identities define what the scoping layer allows",
    ("alerts/management/commands/create_alert_source.py", "*"): "an operator CLI on the host",
    # Issue #1 item 5 replaces this read with a scoped one in the next commit.
    ("messaging/inbound.py", "handle"): "temporary: the inbound fix scopes this read",
}


def environment_owned_model_names() -> set[str]:
    names = {Environment.__name__}
    for model in apps.get_models():
        field_names = {field.name for field in model._meta.concrete_fields}
        if "environment" in field_names:
            names.add(model.__name__)
    return names


def with_parents(tree: ast.AST) -> ast.AST:
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            child.parent = node  # type: ignore[attr-defined]
    return tree


def ancestors(node: ast.AST) -> list[ast.AST]:
    found = []
    while hasattr(node, "parent"):
        node = node.parent
        found.append(node)
    return found


def called_name(call: ast.Call) -> str:
    if isinstance(call.func, ast.Name):
        return call.func.id
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    return ""


def is_scoped(node: ast.AST) -> bool:
    return any(
        isinstance(parent, ast.Call) and called_name(parent) in SCOPING_CALLS
        for parent in ancestors(node)
    )


def last_method_in_chain(node: ast.AST) -> str:
    """The outermost method a query chain like `Model.objects.filter(...).update(...)` calls."""
    last = ""
    while hasattr(node, "parent"):
        parent = node.parent
        if isinstance(parent, ast.Attribute) and parent.value is node:
            last = parent.attr
        elif not (isinstance(parent, ast.Call) and parent.func is node):
            return last
        node = parent
    return last


def enclosing_function(node: ast.AST) -> str:
    for parent in ancestors(node):
        if isinstance(parent, ast.FunctionDef | ast.AsyncFunctionDef):
            return parent.name
    return "<module>"


def is_exempt(relative_path: str, function: str) -> bool:
    return (relative_path, function) in EXEMPT_FUNCTIONS or (
        relative_path,
        "*",
    ) in EXEMPT_FUNCTIONS


def unscoped_reads(path: Path, model_names: set[str]) -> list[str]:
    relative_path = path.relative_to(CORE_ROOT).as_posix()
    tree = with_parents(ast.parse(path.read_text()))
    found = []
    for node in ast.walk(tree):
        is_query = (
            isinstance(node, ast.Attribute)
            and node.attr == "objects"
            and isinstance(node.value, ast.Name)
            and node.value.id in model_names
        )
        if not is_query or is_scoped(node) or last_method_in_chain(node) in WRITE_METHODS:
            continue
        function = enclosing_function(node)
        if not is_exempt(relative_path, function):
            found.append(f"{relative_path}:{node.lineno} in {function}()")
    return found


def test_every_read_of_an_environment_owned_record_goes_through_the_scoping_layer() -> None:
    model_names = environment_owned_model_names()
    sources = [path for path in CORE_ROOT.rglob("*.py") if "migrations" not in path.parts]

    found = [read for path in sorted(sources) for read in unscoped_reads(path, model_names)]

    assert found == []
