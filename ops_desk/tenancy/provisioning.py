"""Writes that set up tenancy: organizations, environments, users, and roles (ADR 0023).

Each function is idempotent. It returns the existing record when there is nothing to change,
and writes an audit entry only when it changes something. An organization has no environment
yet when it is created, so its creation is logged, not audited.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import StrEnum

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AbstractBaseUser
from django.db import transaction

from ops_desk.audit.log import record
from ops_desk.tenancy.identity import Actor
from ops_desk.tenancy.models import Environment, EnvironmentRole, Organization, Role
from ops_desk.tenancy.scoping import within

logger = logging.getLogger(__name__)


class RoleChange(StrEnum):
    """What `grant_role` did."""

    GRANTED = "granted"
    CHANGED = "changed"
    UNCHANGED = "unchanged"


@dataclass(frozen=True)
class RoleGrant:
    """The result of `grant_role`. `previous` is the role the user held before, or None."""

    change: RoleChange
    role: Role
    previous: str | None


def create_organization(actor: Actor, slug: str, name: str) -> tuple[Organization, bool]:
    """Return the organization with `slug`, and True if this call created it."""
    organization, created = Organization.objects.get_or_create(slug=slug, defaults={"name": name})
    if created:
        logger.info(f"{actor.actor_type}:{actor.actor_id} created organization {slug}")
    return organization, created


def create_environment(
    actor: Actor, organization: Organization, slug: str, name: str
) -> tuple[Environment, bool]:
    """Return the environment with `slug` in `organization`, and True if this call created it."""
    with transaction.atomic():
        environment, created = Environment.objects.get_or_create(
            organization=organization, slug=slug, defaults={"name": name}
        )
        if created:
            record(
                actor=actor,
                environment=environment,
                action="environment.create",
                target_type="environment",
                target_id=str(environment.pk),
                payload={"organization": organization.slug, "slug": slug, "name": name},
            )
    return environment, created


def create_user(
    actor: Actor, environment: Environment, username: str, email: str, password: str
) -> AbstractBaseUser:
    """Create a user, and audit it in `environment`, the first environment the user joins.

    A user belongs to no environment, but an audit entry needs one. The caller grants the new
    user a role in `environment` in the same transaction.
    """
    with transaction.atomic():
        user = get_user_model().objects.create_user(
            username=username, email=email, password=password
        )
        record(
            actor=actor,
            environment=environment,
            action="user.create",
            target_type="user",
            target_id=str(user.pk),
            payload={"username": username},
        )
    return user


def grant_role(
    actor: Actor, user: AbstractBaseUser, environment: Environment, role: Role
) -> RoleGrant:
    """Give `user` exactly `role` in `environment`. Return what changed.

    A user holds one role per environment, so a different existing role is replaced.
    """
    with transaction.atomic():
        held = within(
            EnvironmentRole.objects.select_for_update().filter(user=user), environment
        ).first()
        if held is not None and held.role == role:
            return RoleGrant(RoleChange.UNCHANGED, role, held.role)
        if held is None:
            previous = None
            EnvironmentRole.objects.create(user=user, environment=environment, role=role)
        else:
            previous = held.role
            held.role = role
            held.save(update_fields=["role"])
        record(
            actor=actor,
            environment=environment,
            action="environment.role_grant",
            target_type="user",
            target_id=str(user.pk),
            payload={"username": user.get_username(), "role": role, "previous_role": previous},
        )
    change = RoleChange.GRANTED if previous is None else RoleChange.CHANGED
    return RoleGrant(change, role, previous)
