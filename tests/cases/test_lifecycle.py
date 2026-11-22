"""The case state machine: allowed moves succeed and are audited, every other move is refused.

Slice 1 has an HTTP path only for resolve, so these tests drive `transition` and read the
result back through the JSON API.
"""

from __future__ import annotations

import pytest
from alertmanager_payloads import open_case
from django.contrib.auth.models import User
from django.test import Client

from ops_desk.cases.lifecycle import TransitionRefusedError, transition
from ops_desk.cases.models import Case, CaseState
from ops_desk.tenancy.identity import UserIdentity

ALLOWED = {
    ("open", "triaging"),
    ("open", "resolved"),
    ("triaging", "awaiting-human"),
    ("triaging", "remediating"),
    ("awaiting-human", "resolved"),
    ("remediating", "resolved"),
    ("resolved", "open"),
    ("resolved", "closed"),
}
# The path from `open` that reaches each state, through allowed moves only.
PATH_TO = {
    "open": [],
    "triaging": ["triaging"],
    "awaiting-human": ["triaging", "awaiting-human"],
    "remediating": ["triaging", "remediating"],
    "resolved": ["resolved"],
    "closed": ["resolved", "closed"],
}
EVERY_MOVE = [(source, target) for source in PATH_TO for target in PATH_TO if source != target]


def case_in_state(client: Client, token: str, user: User, state: str) -> Case:
    case = Case.objects.get(pk=open_case(client, token))
    for step in PATH_TO[state]:
        case = transition(case, CaseState(step), UserIdentity(user))
    return case


def read_case(client: Client, user: User, case_id: int) -> dict[str, object]:
    client.force_login(user)
    return client.get(f"/api/cases/{case_id}/").json()


@pytest.mark.parametrize(("source", "target"), sorted(ALLOWED))
def test_allowed_move_changes_the_state_and_shows_on_the_timeline(
    client: Client, staging_source_token: str, staging_user: User, source: str, target: str
) -> None:
    case = case_in_state(client, staging_source_token, staging_user, source)

    transition(case, CaseState(target), UserIdentity(staging_user))

    shown = read_case(client, staging_user, case.pk)
    assert shown["state"] == target
    last = [item for item in shown["timeline"] if item["kind"] == "state_change"][-1]
    assert (last["from"], last["to"]) == (source, target)
    assert last["actor"] == {"type": "user", "id": str(staging_user.pk)}


@pytest.mark.parametrize(("source", "target"), [move for move in EVERY_MOVE if move not in ALLOWED])
def test_disallowed_move_is_refused_and_changes_nothing(
    client: Client, staging_source_token: str, staging_user: User, source: str, target: str
) -> None:
    case = case_in_state(client, staging_source_token, staging_user, source)
    before = read_case(client, staging_user, case.pk)

    with pytest.raises(TransitionRefusedError):
        transition(case, CaseState(target), UserIdentity(staging_user))

    assert read_case(client, staging_user, case.pk) == before


def test_every_move_writes_an_audit_entry_with_actor_and_time(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    case = case_in_state(client, staging_source_token, staging_user, "closed")
    client.force_login(staging_user)

    entries = client.get("/api/audit/").json()["entries"]

    moves = [entry for entry in entries if entry["action"] == "case.transition"]
    assert [(entry["payload"]["from"], entry["payload"]["to"]) for entry in moves] == [
        ("resolved", "closed"),
        ("open", "resolved"),
    ]
    for entry in moves:
        assert entry["actor_type"] == "user"
        assert entry["actor_id"] == str(staging_user.pk)
        assert entry["at"]
        assert entry["target"] == {"type": "case", "id": str(case.pk)}


def test_case_opening_starts_the_timeline(
    client: Client, staging_source_token: str, staging_user: User
) -> None:
    case_id = open_case(client, staging_source_token)

    [opened] = read_case(client, staging_user, case_id)["timeline"]

    assert opened["kind"] == "state_change"
    assert (opened["from"], opened["to"]) == (None, "open")
    assert opened["actor"]["type"] == "alert_source"
