"""How the API and the web UI read alerts. Both go through the scoping layer here."""

from __future__ import annotations

from django.db.models import QuerySet

from ops_desk.alerts.models import Alert
from ops_desk.tenancy.identity import Identity
from ops_desk.tenancy.scoping import get_in_scope, scoped


def alerts_in_scope(identity: Identity) -> QuerySet[Alert]:
    """The alerts in the environments `identity` may read, newest first."""
    return scoped(Alert.objects.select_related("environment"), identity)


def later_alerts(alert: Alert) -> QuerySet[Alert]:
    """The alerts that link back to `alert`, oldest first.

    A linked alert always shares its earlier alert's environment, so anyone who may read
    `alert` may read these.
    """
    return alert.later_alerts.order_by("opened_at", "id")


def lock_alert(identity: Identity, alert_id: int) -> Alert:
    """Return the alert with its row locked for update, or raise `Http404`.

    Call inside a transaction. The lock lasts until the transaction ends.
    """
    return get_in_scope(
        Alert.objects.select_for_update().select_related("environment"), identity, pk=alert_id
    )


def alert_in_scope(identity: Identity, alert_id: int) -> Alert:
    """Return the alert, or raise `Http404` if it is missing or out of scope."""
    return get_in_scope(Alert.objects.select_related("environment"), identity, pk=alert_id)
