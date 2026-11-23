"""Each environment's Anthropic API key, read from the deployment's environment variables.

The key for an environment lives in `ANTHROPIC_API_KEY_<ORGANIZATION>__<ENVIRONMENT>`: the
organization's slug and the environment's slug, each in upper case with every character that
is not a letter or a digit turned into `_`, joined by `__`. So `production` in the
`example-org` organization reads `ANTHROPIC_API_KEY_EXAMPLE_ORG__PRODUCTION`.

Distinct slugs can map to one name, such as `example-org` and `example_org`. Such an
environment gets no key at all: `api_key_for` raises, so the session fails and says why,
and no environment ever runs on another's key.

The key is a secret. It is never stored in the database and never logged (ADR 0022).
"""

from __future__ import annotations

import os
import re

from ops_desk.agents.runtime import AgentRuntimeError
from ops_desk.agents.triage_guards import TRIAGE_JOB
from ops_desk.tenancy.models import Environment
from ops_desk.tenancy.scoping import readable_environments

API_KEY_VARIABLE_PREFIX = "ANTHROPIC_API_KEY_"


class AmbiguousApiKeyError(AgentRuntimeError):
    """Another environment maps to the same variable, so the key belongs to neither."""


def variable_part(slug: str) -> str:
    return re.sub(r"[^A-Z0-9]", "_", slug.upper())


def api_key_variable(environment: Environment) -> str:
    """The name of the environment variable that holds `environment`'s API key."""
    organization = variable_part(environment.organization.slug)
    return f"{API_KEY_VARIABLE_PREFIX}{organization}__{variable_part(environment.slug)}"


def api_key_for(environment: Environment) -> str:
    """The environment's API key, or "" if the deployment sets none.

    Raises:
        AmbiguousApiKeyError: another environment in the deployment maps to the same
            variable. The message names the variable and the environments, never the key.
    """
    variable = api_key_variable(environment)
    sharing = [
        str(other)
        for other in readable_environments(TRIAGE_JOB).select_related("organization")
        if other.pk != environment.pk and api_key_variable(other) == variable
    ]
    if sharing:
        raise AmbiguousApiKeyError(
            f"{environment} has no usable API key: {', '.join(sharing)} also maps to "
            f"{variable}. Rename one environment's slug so each has its own variable."
        )
    return os.environ.get(variable, "")
