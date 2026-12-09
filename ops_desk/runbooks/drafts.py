"""Draft runbooks on an alert: record a PR the runner opened, settle it, and pick the link to show.

The runner opens the pull request (ADR 0004). The core only stores what the runner answered,
so the alert can link the draft at once, and moves the link when the runner reports a merge.
"""

from __future__ import annotations

import json
import logging

from django.db import transaction
from django.db.models import Q

from ops_desk import clock
from ops_desk.alerts.models import Alert
from ops_desk.audit.log import AlertAction, record_on_alert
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


def record_opened_draft(actor: Actor, alert: Alert, output: str) -> RunbookDraft | None:
    """Store the PR the runner reports in `output` and audit it. None if `output` is not one.

    The agent opens a draft only when the alert has no runbook or its runbook link is dead
    (ADR 0020). So a draft opened on an alert with a `runbook_url` records that annotation as
    a dead link the draft replaces, and later alerts with the same annotation show the draft.

    Call inside the transaction that stores the tool call's result.
    """
    opened = parsed_opened_pull_request(output)
    if opened is None:
        logger.warning(f"Alert {alert.pk}: the runner's open_runbook_pr answer is not a PR")
        return None
    draft = RunbookDraft.objects.create(
        environment=alert.environment,
        alert=alert,
        alert_name=alert.alert_name,
        repository=opened["repository"],
        path=opened["path"],
        pr_number=opened["number"],
        pull_request_url=opened["pull_request_url"],
        branch=opened["branch"],
        base_branch=opened["base"],
        draft_url=opened["draft_url"],
        main_url=opened["main_url"],
    )
    if alert.runbook_url:
        add_dead_link(alert, draft)
    audit_draft(actor, draft, AlertAction.RUNBOOK_DRAFT_OPENED, alert)
    return draft


def record_dead_link_behind(actor: Actor, alert: Alert, draft: RunbookDraft) -> bool:
    """Record the alert's `runbook_url` as dead and replaced by `draft`, an existing draft.

    The agent calls `open_runbook_pr` when the runbook link is dead, but the alert already has
    an open or merged `draft`, so no second PR opens (ADR 0020). Returns False, and records
    nothing, when the alert has no annotation or a live draft already replaces it.
    """
    if not alert.runbook_url or runbook_url_replaced(alert):
        return False
    with transaction.atomic():
        add_dead_link(alert, draft)
        audit_draft(actor, draft, AlertAction.RUNBOOK_LINK_DEAD, alert)
    return True


def add_dead_link(alert: Alert, draft: RunbookDraft) -> None:
    DeadRunbookLink.objects.create(
        environment=alert.environment, draft=draft, alert=alert, url=alert.runbook_url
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


def drafts_for(alert: Alert) -> Q:
    """The alert's own drafts, and those of earlier alerts of the same alert in its environment."""
    same_alert = Q(alert=alert)
    if not alert.alert_name:
        return same_alert
    return same_alert | Q(environment=alert.environment_id, alert_name=alert.alert_name)


def live_draft(alert: Alert) -> RunbookDraft | None:
    """The newest draft for the alert's `alert_name` that is open or merged, if any."""
    live = within(RunbookDraft.objects.filter(drafts_for(alert)), alert)
    return live.exclude(state=DraftState.CLOSED).first()


def runbook_link(alert: Alert) -> dict[str, object] | None:
    """The runbook to show on the alert: `{"url", "label", "pull_request_url"}`, or None.

    The alert's own `runbook_url` wins, unless an open or merged draft replaced it as dead.
    Otherwise the newest draft shows: on its PR branch labeled "draft, unreviewed" while the
    PR is open, and on the base branch once it merged.
    """
    if alert.runbook_url and not runbook_url_replaced(alert):
        return {"url": alert.runbook_url, "label": "", "pull_request_url": None}
    draft = within(RunbookDraft.objects.filter(drafts_for(alert)), alert).first()
    if draft is None:
        return None
    url, label = {
        DraftState.OPEN: (draft.draft_url, DRAFT_LABEL),
        DraftState.MERGED: (draft.main_url, ""),
        DraftState.CLOSED: (draft.pull_request_url, CLOSED_LABEL),
    }[DraftState(draft.state)]
    return {"url": url, "label": label, "pull_request_url": draft.pull_request_url}


def runbook_url_replaced(alert: Alert) -> bool:
    """True if a live draft for the alert's `alert_name` replaced its `runbook_url` as dead."""
    live = within(RunbookDraft.objects.filter(drafts_for(alert)), alert).exclude(
        state=DraftState.CLOSED
    )
    dead_links = within(DeadRunbookLink.objects.filter(url=alert.runbook_url), alert)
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
            .select_related("alert__environment")
            .filter(state=DraftState.OPEN),
            identity,
        )
        draft = still_open.filter(pk=draft_id).first()
        if draft is None:
            return
        draft.state = DraftState.MERGED if merged else DraftState.CLOSED
        draft.settled_at = clock.now()
        draft.save(update_fields=["state", "settled_at"])
        action = AlertAction.RUNBOOK_DRAFT_MERGED if merged else AlertAction.RUNBOOK_DRAFT_CLOSED
        audit_draft(identity, draft, action, draft.alert)


def audit_draft(actor: Actor, draft: RunbookDraft, action: str, alert: Alert) -> None:
    """Record a draft event on `alert`. `replaces_url` is the alert's annotation, if any."""
    payload = {
        "runbook_draft_id": draft.pk,
        "repository": draft.repository,
        "path": draft.path,
        "pull_request_url": draft.pull_request_url,
        "url": draft.main_url if draft.state == DraftState.MERGED else draft.draft_url,
        "replaces_url": alert.runbook_url,
    }
    record_on_alert(actor, alert, action, payload)
