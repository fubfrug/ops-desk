"""List what a setup has made: organizations, environments, user roles, runners, alert sources.

It prints names, IDs, and states only. It never prints a token or a token hash.
"""

from __future__ import annotations

from django.core.management.base import BaseCommand

from ops_desk import clock
from ops_desk.alerts.models import AlertSource
from ops_desk.runners.models import Runner
from ops_desk.setup_commands import MANAGE, write_next_step
from ops_desk.tenancy.identity import CommandLine
from ops_desk.tenancy.models import EnvironmentRole, Organization
from ops_desk.tenancy.scoping import readable_environments, scoped

READER = CommandLine("list_setup")

# The step to run when a section is empty, in setup order. The first empty section wins.
MISSING_STEP = {
    "Organizations": "create_organization --slug SLUG --name NAME",
    "Environments": "create_environment --organization ORG --slug SLUG --name NAME",
    "Users and roles": (
        "grant_role --organization ORG --environment ENV --username NAME --role operator"
    ),
    "Runners": "create_enrollment_token --organization ORG --environment ENV",
    "Alert sources": "create_alert_source --organization ORG --environment ENV --name NAME",
}


def setup_sections() -> dict[str, list[str]]:
    environments = readable_environments(READER).select_related("organization")
    roles = scoped(
        EnvironmentRole.objects.select_related("user", "environment__organization"), READER
    )
    runners = scoped(Runner.objects.select_related("environment__organization"), READER)
    sources = scoped(AlertSource.objects.select_related("environment__organization"), READER)
    now = clock.now()
    return {
        "Organizations": [
            f"{organization.slug}  {organization.name}"
            for organization in Organization.objects.order_by("slug")
        ],
        "Environments": [
            f"{environment}  {environment.name}"
            for environment in environments.order_by("organization__slug", "slug")
        ],
        "Users and roles": [
            f"{role.user.get_username()}  {role.role} in {role.environment}"
            for role in roles.order_by("user__username", "environment__slug")
        ],
        "Runners": [
            f"{runner.pk}  {runner.name}  {runner.environment}  {runner.state(now)}"
            for runner in runners.order_by("pk")
        ],
        "Alert sources": [
            f"{source.pk}  {source.name}  {source.environment}" for source in sources.order_by("pk")
        ],
    }


class Command(BaseCommand):
    """`manage.py list_setup`. Reads only."""

    help = "List organizations, environments, user roles, runners, and alert sources."

    def handle(self, *args: object, **options: object) -> None:
        sections = setup_sections()
        for title, rows in sections.items():
            self.stdout.write(title)
            for row in rows or ["(none)"]:
                self.stdout.write(f"  {row}")
        missing = next((title for title, rows in sections.items() if not rows), None)
        if missing is not None:
            write_next_step(self.stdout, f"{MANAGE} {MISSING_STEP[missing]}")
