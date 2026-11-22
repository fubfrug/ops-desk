"""Postgres advisory locks that last until the current transaction ends."""

from __future__ import annotations

from django.db import connection


def hold_transaction_lock(key: str) -> None:
    """Wait for, then hold, the advisory lock named `key` until the transaction ends.

    Call this inside `transaction.atomic()`. Outside one, the lock is released at once.
    """
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", [key])
