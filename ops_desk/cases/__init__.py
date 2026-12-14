"""History only: the migrations that built the case tables of release 0.1.0.

The models moved to `ops_desk.alerts` (ADR 0024). Their migrations stay here, because the
migrations of other apps depend on them and existing installs have them applied.
"""

from __future__ import annotations
