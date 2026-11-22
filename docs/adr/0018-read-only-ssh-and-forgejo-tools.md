# ADR 0018: Read-only SSH through a ForceCommand key, and Forgejo read through the contents API

> **Critical invariant:** the core never holds environment credentials, and the runner's local
> policy has the final say on which hosts and endpoints a credential reaches. See
> [ADR 0004](0004-runner-trust-model.md) and [ADR 0014](0014-evidence-tool-calls-and-the-runner-policy-file.md).

Status: accepted, 2026-11-22

## Context

Ticket #10 adds the last two read-only evidence tools from the
[spec](../spec.md): read-only SSH through a `ForceCommand` key, and Forgejo read access.
[ADR 0014](0014-evidence-tool-calls-and-the-runner-policy-file.md) fixed the shape of a tool
call, the policy file, and the held credentials file. It left open how SSH hosts are listed,
how an SSH key is held, and what the Forgejo tool returns.

## Decision

### The `ssh` tool

- Arguments: `host` and `command`, both required strings.
- The runner calls the system `ssh` binary with `BatchMode`, `IdentitiesOnly`, strict host key
  checking, no user config (`-F /dev/null`), and a 30-second limit. The runner image installs
  `openssh-client`.
- Read-only is enforced on the host. The key's public half sits behind a `ForceCommand`, so
  the host runs its own forced command and sees the request only as `SSH_ORIGINAL_COMMAND`.
  The forced command decides which read-only commands it answers. That script lives in the
  Floor Watch infrastructure repo, not here.
- The policy lists hosts, not endpoints, as exact names:

  ```toml
  [credentials.ssh]
  hosts = ["web-1.floorwatch.internal"]
  ```

- A host must look like a host name or address and may not start with `-`, so it can never
  be read as an `ssh` option, even if the policy lists such a name by mistake.
- The held credential is the `[ssh]` table. `endpoint` is the login user. `private_key` holds
  the key itself and `known_hosts` holds the hosts' public keys, both as secret values. The
  runner writes them to a private temporary directory for each call. Holding the key text, not
  a path, means the redactor scrubs the key if it ever shows up in output.
- Exit status 255 (SSH itself failed) is a `ToolError`. Any other non-zero status is the
  command's own result: the output comes back with `[exit status N]` and any standard error.

### The `forgejo_read` tool

- Arguments: `repository` (`owner/name`, required), `path` (default: the root), and `ref`
  (default: the default branch).
- The runner sends one `GET` to `/api/v1/repos/{owner}/{repo}/contents/{path}` with the held
  token. The token should have only the `read:repository` scope.
- The policy checks the credential's endpoint, as for PromQL.
- A file comes back as its decoded text, so the redactor sees the real content and not base64.
  A directory comes back as one `type<TAB>path` line per entry.
- A path containing `..` is refused as a `ToolError`.

### Shared argument checks

`runner.tool_arguments` holds `ToolArgumentError` and the checks every tool runs again on its
arguments, since the runner trusts nothing from the core.

## Consequences

- A compromised core can ask for any command, but only on hosts the policy lists, and only the
  forced command decides what runs there.
- The runner holds no write credential for Forgejo in this ticket. Ticket #13 adds a separate
  tool that can only open draft runbook PRs, with its own credential and policy entry.
- Every held value except `endpoint` is redacted. Keep held values long and unique: a short
  value, such as a two-letter password, would be scrubbed from every place it appears.

## Alternatives considered

- **An SSH library such as Paramiko or AsyncSSH.** Rejected: a new runner dependency, and
  OpenSSH's own host key checking and options are better understood.
- **A key file path in the held credentials.** Rejected: every non-endpoint value is a secret,
  so the path would be redacted from output, and the key text itself would not be.
- **The Forgejo raw file endpoint.** Rejected: it cannot list a directory, and the agent needs
  to find runbooks.
- **A repository allowlist in the policy.** Deferred: the endpoint check and the token's
  scope limit what the tool reads. Add `repositories` per credential if one runner must read
  only some repositories.
