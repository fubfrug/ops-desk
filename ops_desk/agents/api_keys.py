"""Each environment's Anthropic API key, read from the deployment's environment variables.

The key for an environment lives in `ANTHROPIC_API_KEY_<SLUG>`: the slug in upper case,
with every character that is not a letter or a digit turned into `_`. So `production`
reads `ANTHROPIC_API_KEY_PRODUCTION` and `floor-watch` reads `ANTHROPIC_API_KEY_FLOOR_WATCH`.

The key is a secret. It is never stored in the database and never logged (ADR 0022).
"""

from __future__ import annotations

import os
import re

from ops_desk.tenancy.models import Environment

API_KEY_VARIABLE_PREFIX = "ANTHROPIC_API_KEY_"


def api_key_variable(environment: Environment) -> str:
    """The name of the environment variable that holds `environment`'s API key."""
    return API_KEY_VARIABLE_PREFIX + re.sub(r"[^A-Z0-9]", "_", environment.slug.upper())


def api_key_for(environment: Environment) -> str:
    """The environment's API key, or "" if the deployment sets none."""
    return os.environ.get(api_key_variable(environment), "")
