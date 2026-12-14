# ADR 0015: The messaging seam, topic posts from the audit log, and chat account links

Status: accepted, 2026-11-22. Partly superseded by
[ADR 0024](./0024-events-alerts-and-incidents-replace-cases.md).

## Context

Ticket #14 adds the messaging seam from [ADR 0003](./0003-adapter-seams.md) and its Telegram
adapter. The [spec](../spec.md#messaging) asks for one forum topic per case, comments in
both directions, linking with a one-time code, and long-polling. It does not say how timeline
events reach the topic, how the core tells a phone comment from a web comment, or where the
supergroup is configured.

## Decision

### Seam

`ops_desk/messaging/seam.py` defines `Messenger` with `create_topic(title, group)`,
`post(conversation, text, notify)`, and `receive()`. A conversation is an opaque string the
adapter gives out: Telegram uses `<chat id>/<thread id>` for a topic and `<chat id>` for a
direct chat. `configured.messenger()` returns the Telegram adapter, or None when
`TELEGRAM_BOT_TOKEN` is unset. None turns messaging off.

### Outbound: one job per case audit entry

- A `post_save` receiver on `AuditEntry` defers the `post_case_event` job for every entry
  whose target is a case, inside the same transaction. The cases app knows nothing about
  messaging.
- The job runs with the Procrastinate lock `case-topic:<case id>`, so one case's posts keep
  their order and its topic is created once, by the first event.
- Any case action posts. Known actions (`case.open`, `case.transition`, `case.comment`) get
  their own text. An unknown action, such as a triage result before its text exists, posts
  as the action name and its payload.
- A tool call posts one line when it finishes (`case.tool_result`: tool, status, actor). The
  request (`case.tool_call`) posts nothing, and neither posts arguments or output. Those stay
  on the case page.
- On a case with severity `page`, `case.open` and a reopen (`resolved` -> `open` when the
  alert fires again) post with a notification. All other posts are silent, so `ticket`
  alerts do not ring the phone. The reopen rule was added on 2026-11-22 for story 9; a
  ringing post that cannot reach Telegram also goes to the email fallback.
- If Telegram cannot be reached, the job fails and stays in the queue. Ticket #15 adds the
  email fallback.

### Inbound: a separate long-poll process

- `manage.py run_bot` long-polls the Bot API (`getUpdates`, 50 s). The core needs no inbound
  webhook. Run exactly one bot process per deployment.
- The bot resolves the sender's linked user first, then reads the topic through the scoping
  layer as that user. A message in a case topic the user may read becomes a comment through
  `operator_actions.comment_as`, so the role check matches the web UI. A viewer gets a
  refusal reply that names the environment, which the viewer may read.
- A topic whose case the user may not read is treated like a conversation that is no case
  topic: no comment and no reply, so the bot confirms nothing about that environment
  (amended 2026-11-22; the first version replied with a refusal that named it).
- A message from an unlinked account adds nothing, and the bot replies with how to link.
- The comment is already in the topic, so a context flag stops the receiver from posting
  it back.
- Messages outside case topics are ignored in slice 1 (the General topic is slice 2).
- Partly superseded by [ADR 0024](./0024-events-alerts-and-incidents-replace-cases.md#messaging-and-the-ticket-store):
  a topic no longer always maps to one record. In the shared alerts topic, a reply to an
  alert's post is a comment on that alert.

### Chat account links

- A user gets a 10-character one-time code from `POST /api/chat-links/codes/` or the Chat
  links page, then sends `/link <code>` to the bot. Codes expire after 15 minutes and work
  once. Only their SHA-256 is stored.
- A link stores the provider and the external account ID, and belongs to the user, not to an
  environment. One account speaks for one user; a new code moves the account to its user.
- Each link writes a `chat_account.link` audit entry in every environment where the user
  holds a role, since the link lets that account comment there.

### Configuration

Each environment has its own supergroup, named by its `telegram_chat_id` setting (amended
2026-11-22; the first version had one supergroup and a `TELEGRAM_CHAT_ID` variable). One bot
serves every group, so `TELEGRAM_BOT_TOKEN` stays one deployment environment variable. A
topic opens in its case's environment's group, and its conversation carries that chat ID, so
every later post and every reply lands in the same group. An environment with an empty
`telegram_chat_id` posts nothing, and the delivery job logs a warning. Topic titles start
with `#<case id> [<environment>]`. The bot must be an admin with the "manage topics"
right, so it can create topics and read every message.

## Consequences

- A triage ticket needs no messaging code: an audit entry on the case reaches the topic. It
  should add its own text in `case_event_text.py`.
- Every case audit entry costs one job row while messaging is on.
- The Telegram adapter keeps the update offset in memory. A bot restart may deliver the last
  batch again, so a phone comment may appear twice after a crash.
- Separate supergroups per environment need a per-environment chat ID later.

## Alternatives considered

- **Explicit calls from `lifecycle.transition` and `add_comment`.** Rejected: it couples the
  cases app to messaging, and each new timeline event would need its own call.
- **`transaction.on_commit` with a direct send.** Rejected: a Telegram outage would lose the
  post. The job keeps it.
- **A Telegram webhook.** Rejected by the spec: the core must need no public inbound port.
- **Per-environment chat ID as a setting.** Deferred: Floor Watch has one operator and one
  group.
