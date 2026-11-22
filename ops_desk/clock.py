"""The core's one source of the current time. Tests swap the source to control time.

Call `clock.now()` wherever the core needs the time, and use `clock.now` (not called) as a
model field default. Never call `timezone.now` directly in the core.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime

from django.utils import timezone

_source: Callable[[], datetime] = timezone.now


def now() -> datetime:
    return _source()


@contextmanager
def time_source(source: Callable[[], datetime]) -> Iterator[None]:
    """Read the time from `source` inside the block, then go back to the previous source."""
    global _source
    previous = _source
    _source = source
    try:
        yield
    finally:
        _source = previous
