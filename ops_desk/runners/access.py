"""Who may enroll and revoke runners: an operator or approver in the runner's environment.

A viewer may see runners but not change them. Someone with no role gets "not found" from the
scoping layer before this check runs.
"""

from __future__ import annotations

from django.contrib.auth.models import AbstractBaseUser
from django.core.exceptions import PermissionDenied

from ops_desk.runners.models import Runner
from ops_desk.tenancy.identity import UserIdentity
from ops_desk.tenancy.models import Environment, may_write
from ops_desk.tenancy.scoping import environment_in_scope, get_in_scope


def require_manager(user: AbstractBaseUser, environment: Environment) -> None:
    """Raises: PermissionDenied: the user's role in `environment` cannot manage runners."""
    if not may_write(user, environment.pk):
        raise PermissionDenied("your role cannot manage runners in this environment")


def managed_environment(user: AbstractBaseUser, slug: str) -> Environment:
    """Raises: Http404 when out of scope; PermissionDenied when the role is too low."""
    environment = environment_in_scope(UserIdentity(user), slug)
    require_manager(user, environment)
    return environment


def managed_runner(user: AbstractBaseUser, runner_id: int) -> Runner:
    """Raises: Http404 when out of scope; PermissionDenied when the role is too low."""
    runner = get_in_scope(
        Runner.objects.select_related("environment"), UserIdentity(user), pk=runner_id
    )
    require_manager(user, runner.environment)
    return runner
