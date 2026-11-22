# ADR 0005: Scope records by organization and environment from the start

Status: accepted, 2026-11-21

## Context

v1 has one organization. A later SaaS or MSP version needs tenants, and an MSP needs a second
level: the MSP and its clients. Adding tables later is an easy migration. Changing identity
later is not, because users, approver roles, agent tokens, and audit actors all refer to
"who," and that code is security-critical.

## Decision

- Every record belongs to an `Environment`. Every environment belongs to an `Organization`.
- A user belongs to an organization and holds a role in each environment.
- All queries go through one scoping layer.
- v1 builds only that. Signup, invitations, billing, organization-level settings inheritance,
  and views across environments are not built.

## Consequences

- Floor Watch can run `production` and `staging` with different approvers and rules right away.
- An MSP client maps to an environment with no redesign.
- The identity model is settled while it is cheap to change.
- The cost is about one day of work plus tests, and one more concept while there is one
  organization.

## Alternatives considered

- **No tenancy until needed.** Rejected: retrofitting scoping into approval and token code is
  the risky kind of rewrite.
- **Environment only, organization later.** Rejected: it saves about a day but leaves the
  identity model open.
