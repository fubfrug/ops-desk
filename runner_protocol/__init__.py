"""The protocol the core and the runner speak over the runner WebSocket.

Both `ops_desk` and `runner` import this package. It imports neither of them, and no web
framework, so the runner can ship it without the core (ADR 0007). import-linter enforces that.
"""

from __future__ import annotations
