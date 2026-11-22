"""The scoping layer: the only way to query environment-owned records (ADR 0005).

Every view, job, and tool reads environment-owned records through these functions. Each
takes the acting identity and limits the result to the environments that identity may read.
A record outside that set does not exist as far as the caller can tell: lookups raise
`Http404`, never a "forbidden" error, so the response does not confirm the record exists.

Background jobs read as a `SystemTimer` named after the job. `within` narrows a query to the
environment of a record the caller already read through this layer, for code such as the
settings store and the ticket store that receives that record instead of an identity.
"""

from __future__ import annotations

from django.db.models import Model, QuerySet
from django.http import Http404

from ops_desk.tenancy.identity import Identity
from ops_desk.tenancy.models import Environment


def readable_environments(identity: Identity) -> QuerySet[Environment]:
    return identity.readable_environments()


def environment_in_scope(identity: Identity, slug: str) -> Environment:
    """Return the readable environment with this slug, or raise `Http404`."""
    try:
        return readable_environments(identity).get(slug=slug)
    except Environment.DoesNotExist as error:
        raise Http404("not found") from error


def scoped[RecordT: Model](queryset: QuerySet[RecordT], identity: Identity) -> QuerySet[RecordT]:
    """Limit `queryset` to records whose `environment` the identity may read."""
    return queryset.filter(environment__in=readable_environments(identity))


def within[RecordT: Model](
    queryset: QuerySet[RecordT], owner: Environment | Model
) -> QuerySet[RecordT]:
    """Limit `queryset` to the environment of `owner`.

    `owner` is an environment, or an environment-owned record, that the caller already read
    through `scoped` or `get_in_scope`. The result never leaves that one environment.
    """
    environment_id = owner.pk if isinstance(owner, Environment) else owner.environment_id
    return queryset.filter(environment_id=environment_id)


def get_in_scope[RecordT: Model](
    queryset: QuerySet[RecordT], identity: Identity, **lookup: object
) -> RecordT:
    """Return the one in-scope record that matches `lookup`, or raise `Http404`."""
    try:
        return scoped(queryset, identity).get(**lookup)
    except queryset.model.DoesNotExist as error:
        raise Http404("not found") from error
