"""Django app config for the built-in ticket store."""

from __future__ import annotations

from django.apps import AppConfig


class TicketsConfig(AppConfig):
    """Registers the built-in ticket store's models under the `tickets` app label."""

    name = "ops_desk.tickets"
    label = "tickets"
