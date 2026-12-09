"""Organization, environment, and the role a user holds in each environment.

Every environment-owned record has a foreign key named `environment` to `Environment`.
The scoping layer in `ops_desk.tenancy.scoping` relies on that name.
"""

from __future__ import annotations

from django.conf import settings
from django.contrib.auth.models import AbstractBaseUser
from django.db import models


class Organization(models.Model):
    """A tenant. v1 has one; an MSP or SaaS version has many (ADR 0005)."""

    name = models.CharField(max_length=200)
    slug = models.SlugField(unique=True)

    def __str__(self) -> str:
        return self.slug


class Environment(models.Model):
    """A place with its own rules, such as `production` or `staging`. An MSP client maps here."""

    organization = models.ForeignKey(
        Organization, on_delete=models.PROTECT, related_name="environments"
    )
    name = models.CharField(max_length=200)
    slug = models.SlugField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "slug"], name="environment_slug_unique_per_organization"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.organization.slug}/{self.slug}"


class Role(models.TextChoices):
    """What a user may do in one environment. Every role may read the environment."""

    VIEWER = "viewer"
    OPERATOR = "operator"
    APPROVER = "approver"


# Roles that may change an environment's records: work alerts, change settings, manage runners.
# A viewer may only read.
WRITING_ROLES = (Role.OPERATOR, Role.APPROVER)


class EnvironmentRole(models.Model):
    """The one role a user holds in one environment. No row means no access at all."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="environment_roles"
    )
    environment = models.ForeignKey(Environment, on_delete=models.CASCADE, related_name="roles")
    role = models.CharField(max_length=20, choices=Role)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "environment"], name="one_role_per_user_per_environment"
            ),
            models.CheckConstraint(
                condition=models.Q(role__in=Role.values), name="environment_role_is_known"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.user} is {self.role} in {self.environment}"


def may_write(user: AbstractBaseUser, environment_id: int) -> bool:
    """True if the user holds one of the `WRITING_ROLES` in the environment."""
    return EnvironmentRole.objects.filter(
        user=user, environment_id=environment_id, role__in=WRITING_ROLES
    ).exists()
