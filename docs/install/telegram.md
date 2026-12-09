# Telegram

> **Critical invariant:** never write the bot token in a file that git tracks. It goes only in
> the core's `.env`. See [ADR 0015](../adr/0015-messaging-seam-and-telegram-topics.md).

With Telegram on, each alert gets its own forum topic in its environment's supergroup. Each
entry on the alert's timeline posts to the topic. People reply in the topic to comment on the alert from a phone. A
`page` alert rings the phone when it opens or reopens. Every other post is silent.

Messaging stays off until you set `TELEGRAM_BOT_TOKEN`. One bot serves every environment.
Each environment posts to its own supergroup, named by its `telegram_chat_id` setting.

## Create the bot

1. Open a chat with [@BotFather](https://t.me/BotFather) in Telegram.
2. Send `/newbot`.
3. Answer the prompts for the bot's name. BotFather replies with the bot's token.
4. Store the token in your password manager.

## Create a supergroup for each environment

Do these steps once for each environment, such as `acme/production`.

1. Create a new group in Telegram, such as "Acme production".
2. Open the group's settings.
3. Turn on **Topics**. Telegram makes the group a supergroup.
4. Add the bot to the group.
5. Make the bot an admin with the **Manage Topics** right. The bot needs this right to create
   a topic for each alert and to read every message.
6. Send any message in the group, such as `hello`, so the bot has an update to read.

## Find each group's chat ID

Read the chat ID from the Bot API before the `bot` service starts. While the `bot` service
runs, it takes every update first.

1. Put the bot token in a shell variable without echoing it:

   ```bash
   read -r -s -p 'Bot token: ' TELEGRAM_BOT_TOKEN; echo
   ```

2. Ask the Bot API for recent updates. `--config -` keeps the token off the command line:

   ```bash
   printf 'url = "https://api.telegram.org/bot%s/getUpdates"\n' "$TELEGRAM_BOT_TOKEN" \
       | curl --silent --config - | grep -o '"chat":{"id":-[0-9]*,"title":"[^"]*"'
   ```

   The output has one line for each group, such as
   `"chat":{"id":-1001234567890,"title":"Acme production"`.

3. Write down each group's ID, with its minus sign.
4. Clear the variable: `unset TELEGRAM_BOT_TOKEN`.

If the output is empty, send another message in the group and run step 2 again.

## Turn on the bot

1. Open `.env` in the core folder.
2. Set `TELEGRAM_BOT_TOKEN` to the bot's token.
3. Start the core with the `telegram` profile:

   ```bash
   docker compose --profile telegram up -d --wait
   ```

   The output shows `Container ops-desk-bot-1 Started`.

4. Check the bot's log:

   ```bash
   docker compose logs bot
   ```

   The output shows `Bot loop started for telegram`.

Run exactly one `bot` service for the whole deployment. Two bots fight over the same updates.

To start the bot with every later `docker compose up`, add `COMPOSE_PROFILES=telegram` to
`.env`. Without that line, each `docker compose up` command needs `--profile telegram`.

## Point each environment at its group

1. Sign in to `https://ops.example.com/settings/` as an operator or approver.
2. Select the environment.
3. Set `telegram_chat_id` to the group's chat ID, such as `-1001234567890`.
4. Save the setting.

An environment with an empty `telegram_chat_id` posts nothing, and the worker logs a warning.

## Link your Telegram account

The bot accepts comments only from Telegram accounts linked to an `ops-desk` user. Each person
links their own account.

1. Sign in to `https://ops.example.com/chat-links/`.
2. Click **Get a link code**. The page shows a 10-character code. The code works once and
   expires after 15 minutes.
3. Open a direct chat with the bot in Telegram.
4. Send `/link CODE`, with the code from step 2. The bot replies `Linked. Your messages in
   alert topics now count as comments by olive.`

A message from an account that is not linked adds nothing, and the bot replies with how to
link. A `viewer` who writes in a topic gets a refusal.

## Check that posts arrive

1. Send a [test alert](alertmanager.md#send-a-test-alert) with a new `fingerprint` value.
2. Open the environment's group in Telegram. A topic named `#2 [production] Test alert from
   the install guide` appears, with the alert number of your test.
3. Reply in the topic. The reply appears as a comment on the alert page.

## Next step

[Turn on the email fallback and metrics](email-and-metrics.md).
