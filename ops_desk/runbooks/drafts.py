"""Draft runbooks on a case: record a PR the runner opened, settle it, and pick the link to show.

The runner opens the pull request (ADR 0004). The core only stores what the runner answered,
so the case can link the draft at once, and moves the link when the runner reports a merge.
"""

from __future__ import annotations

import json
import logging

from django.db import transaction
from django.db.models import Q

from ops_desk import clock
from ops_desk.audit.log import CaseAction, record_on_case
from ops_desk.cases.models import Case
from ops_desk.runbooks.models import DeadRunbookLink, DraftState, RunbookDraft
from ops_desk.tenancy.identity import Actor, Identity
from ops_desk.tenancy.scoping import scoped, within

logger = logging.getLogger(__name__)

DRAFT_LABEL = "draft, unreviewed"
CLOSED_LABEL = "draft PR closed without merging"

OPENED_FIELDS = {
    "repository": str,
    "path": str,
    "number": int,
    "pull_request_url": str,
    "branch": str,
    "base": str,
    "draft_url": str,
    "main_url": str,
}


def record_opened_draft(actor: Actor, case: Case, output: str) -> RunbookDraft | None:
    """Store the PR the runner reports in `output` and audit it. None if `output` is not one.

    The agent opens a draft only when the case has no runbook or its runbook link is dead
    (ADR 0020). So a draft opened on a case with a `runbook_url` records that annotation as
    a dead link the draft replaces, and later cases with the same annotation show the draft.

    Call inside the transaction that stores the tool call's result.
    """
    opened = parsed_opened_pull_request(output)
    if opened is None:
        logger.warning(f"Case {case.pk}: the runner's open_runbook_pr answer is not a PR")
        return None
    draft = RunbookDraft.objects.create(
        environment=case.environment,
        case=case,
        alert_name=case.alert_name,
        repository=opened["repository"],
        path=opened["path"],
        pr_number=opened["number"],
        pull_request_url=opened["pull_request_url"],
        branch=opened["branch"],
        base_branch=opened["base"],
        draft_url=opened["draft_url"],
        main_url=opened["main_url"],
    )
    if case.runbook_url:
        add_dead_link(case, draft)
    audit_draft(actor, draft, CaseAction.RUNBOOK_DRAFT_OPENED, case)
    return draft


def record_dead_link_behind(actor: Actor, case: Case, draft: RunbookDraft) -> bool:
    """Record the case's `runbook_url` as dead and replaced by `draft`, an existing draft.

    The agent calls `open_runbook_pr` when the runbook link is dead, but the alert already has
    an open or merged `draft`, so no second PR opens (ADR 0020). Returns False, and records
    nothing, when the case has no annotation or a live draft already replaces it.
    """
    if not case.runbook_url or runbook_url_replaced(case):
        return False
    with transaction.atomic():
        add_dead_link(case, draft)
        audit_draft(actor, draft, CaseAction.RUNBOOK_LINK_DEAD, case)
    return True


def add_dead_link(case: Case, draft: RunbookDraft) -> None:
    DeadRunbookLink.objects.create(
        environment=case.environment, draft=draft, case=case, url=case.runbook_url
    )


def parsed_opened_pull_request(output: str) -> dict[str, object] | None:
    try:
        opened = json.loads(output)
    except json.JSONDecodeError:
        return None
    if not isinstance(opened, dict):
        return None
    for name, kind in OPENED_FIELDS.items():
        if not isinstance(opened.get(name), kind):
            return None
    links = (opened["pull_request_url"], opened["draft_url"], opened["main_url"])
    if not all(str(link).startswith(("https://", "http://")) for link in links):
        return None
    return opened


def drafts_for(case: Case) -> Q:
    """The case's own drafts, and those of earlier cases of the same alert in its environment."""
    same_case = Q(case=case)
    if not case.alert_name:
        return same_case
    return same_case | Q(environment=case.environment_id, alert_name=case.alert_name)


def live_draft(case: Case) -> RunbookDraft | None:
    """The newest draft for the case's alert that is open or merged, if any."""
    live = within(RunbookDraft.objects.filter(drafts_for(case)), case)
    return live.exclude(state=DraftState.CLOSED).first()


def runbook_link(case: Case) -> dict[str, object] | None:
    """The runbook to show on the case: `{"url", "label", "pull_request_url"}`, or None.

    The alert's own `runbook_url` wins, unless an open or merged draft replaced it as dead.
    Otherwise the newest draft shows: on its PR branch labeled "draft, unreviewed" while the
    PR is open, and on the base branch once it merged.
    """
    if case.runbook_url and not runbook_url_replaced(case):
        return {"url": case.runbook_url, "label": "", "pull_request_url": None}
    draft = within(RunbookDraft.objects.filter(drafts_for(case)), case).first()
    if draft is None:
        return None
    url, label = {
        DraftState.OPEN: (draft.draft_url, DRAFT_LABEL),
        DraftState.MERGED: (draft.main_url, ""),
        DraftState.CLOSED: (draft.pull_request_url, CLOSED_LABEL),
    }[DraftState(draft.state)]
    return {"url": url, "label": label, "pull_request_url": draft.pull_request_url}


def runbook_url_replaced(case: Case) -> bool:
    """True if a live draft for the case's alert replaced its `runbook_url` as dead."""
    live = within(RunbookDraft.objects.filter(drafts_for(case)), case).exclude(
        state=DraftState.CLOSED
    )
    dead_links = within(DeadRunbookLink.objects.filter(url=case.runbook_url), case)
    return dead_links.filter(draft__in=live).exists()


def open_drafts(identity: Identity) -> list[RunbookDraft]:
    """The open drafts in the environments `identity` may read, such as a runner's own."""
    return list(scoped(RunbookDraft.objects.filter(state=DraftState.OPEN), identity))


def settle_draft(identity: Identity, draft_id: int, state: str, merged: bool) -> None:
    """Apply a PR state the runner reported. An open PR, or a draft already settled, is a no-op."""
    if state != "closed":
        return
    with transaction.atomic():
        still_open = scoped(
            RunbookDraft.objects.select_for_update()
            .select_related("case__environment")
            .filter(state=DraftState.OPEN),
            identity,
        )
        draft = still_open.filter(pk=draft_id).first()
        if draft is None:
            return
        draft.state = DraftState.MERGED if merged else DraftState.CLOSED
        draft.settled_at = clock.now()
        draft.save(update_fields=["state", "settled_at"])
        action = CaseAction.RUNBOOK_DRAFT_MERGED if merged else CaseAction.RUNBOOK_DRAFT_CLOSED
        audit_draft(identity, draft, action, draft.case)


def audit_draft(actor: Actor, draft: RunbookDraft, action: str, case: Case) -> None:
    """Record a draft event on `case`. `replaces_url` is the case's annotation, if any."""
    payload = {
        "runbook_draft_id": draft.pk,
        "repository": draft.repository,
        "path": draft.path,
        "pull_request_url": draft.pull_request_url,
        "url": draft.main_url if draft.state == DraftState.MERGED else draft.draft_url,
        "replaces_url": case.runbook_url,
    }
    record_on_case(actor, case, action, payload)
