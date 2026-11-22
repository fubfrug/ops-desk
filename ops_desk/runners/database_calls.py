"""Run database work from code that lives on a long-lived runner connection."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from functools import wraps

from asgiref.sync import sync_to_async
from django.db import close_old_connections, connection


def database_call[**Params, Result](
    function: Callable[Params, Result],
) -> Callable[Params, Awaitable[Result]]:
    """Run `function` off the event loop, then release the database connection.

    Django closes connections at the end of each HTTP request. A WebSocket lives far longer,
    so each database call here closes its connection the same way. Inside an open atomic
    block (tests run inside one) the block's owner manages the connection instead.
    """

    @wraps(function)
    def run_and_release(*args: Params.args, **kwargs: Params.kwargs) -> Result:
        try:
            return function(*args, **kwargs)
        finally:
            if not connection.in_atomic_block:
                close_old_connections()

    return sync_to_async(run_and_release)
