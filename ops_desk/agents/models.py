"""Agent sessions: one row per session, with its token, scopes, result, and transcript.

The table stores only a SHA-256 of each session token. The token works only while the
session is running and before `expires_at`. A session's scopes can never include approve:
`AgentSession.start` refuses it, and a check constraint refuses it in the database too.
"""

from __future__ import annotations

from datetime import datetime

from django.db import models

from ops_desk import clock
from ops_desk.alerts.models import Alert
from ops_desk.stored_tokens import new_token, token_hash

# The scope that approves actions. No agent session may ever hold it (spec invariant).
APPROVE_SCOPE = "approve"


class SessionScope(models.TextChoices):
    """What a session token may do. There is deliberately no approve member."""

    READ_ALERT = "alert:read"
    CALL_EVIDENCE_TOOLS = "evidence:call"
    OPEN_RUNBOOK_PR = "runbook:open_pr"


TRIAGE_SCOPES = (
    SessionScope.READ_ALERT,
    SessionScope.CALL_EVIDENCE_TOOLS,
    SessionScope.OPEN_RUNBOOK_PR,
)


class ApproveScopeRefusedError(ValueError):
    """Someone asked for an agent session that may approve. That is never allowed."""


class SessionState(models.TextChoices):
    """`running` until the session ends. Only a running session's token works.

    `stopped` means the core stopped the session because it went over its budget.
    """

    RUNNING = "running"
    FINISHED = "finished"
    FAILED = "failed"
    STOPPED = "stopped"


class AgentSession(models.Model):
    """One agent session on one alert.

    `result` is the normalized triage result. `transcript` is the runtime's record of the
    session; the transcript purge job (ticket #12) empties it after the retention period.
    """

    environment = models.ForeignKey(
        "tenancy.Environment", on_delete=models.PROTECT, related_name="agent_sessions"
    )
    alert = models.ForeignKey(
        "alerts.Alert", on_delete=models.PROTECT, related_name="agent_sessions"
    )
    # Every alert the session triages: its own `alert`, plus the rest of a storm group.
    covered_alerts = models.ManyToManyField("alerts.Alert", related_name="covering_sessions")
    token_hash = models.CharField(max_length=64, unique=True)
    scopes = models.JSONField()
    model = models.CharField(max_length=100)
    state = models.CharField(max_length=20, choices=SessionState, default=SessionState.RUNNING)
    started_at = models.DateTimeField(default=clock.now)
    expires_at = models.DateTimeField()
    ended_at = models.DateTimeField(null=True, blank=True)
    tokens_used = models.PositiveIntegerField(default=0)
    result = models.JSONField(null=True, blank=True)
    transcript = models.TextField(blank=True)

    class Meta:
        ordering = ["started_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(state__in=SessionState.values),
                name="agent_session_state_is_known",
            ),
            models.CheckConstraint(
                condition=~models.Q(scopes__contains=[APPROVE_SCOPE]),
                name="agent_session_never_approves",
            ),
        ]

    def __str__(self) -> str:
        return f"agent session {self.pk} on alert {self.alert_id}"

    @classmethod
    def start(
        cls, *, alert: Alert, scopes: tuple[str, ...], model: str, expires_at: datetime
    ) -> tuple[AgentSession, str]:
        """Create a running session with a new random token. Return the session and token.

        Raises:
            ApproveScopeRefusedError: `scopes` holds the approve scope.
            ValueError: `scopes` holds a scope that does not exist.
        """
        if APPROVE_SCOPE in scopes:
            raise ApproveScopeRefusedError("an agent session may never hold the approve scope")
        unknown = set(scopes) - set(SessionScope.values)
        if unknown:
            raise ValueError(f"unknown agent session scopes: {sorted(unknown)}")
        token = new_token()
        session = cls.objects.create(
            environment=alert.environment,
            alert=alert,
            token_hash=token_hash(token),
            scopes=sorted(scopes),
            model=model,
            expires_at=expires_at,
        )
        return session, token

    @classmethod
    def authenticate(cls, token: str) -> AgentSession | None:
        """Return the running, unexpired session that owns `token`, or None."""
        if not token:
            return None
        live = cls.objects.filter(state=SessionState.RUNNING, expires_at__gt=clock.now())
        return live.select_related("environment").filter(token_hash=token_hash(token)).first()
