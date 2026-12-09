# Phase 4: the always-on box, briefings and alerts

A sleeping laptop can't brief you at 7:30. This phase moves the service to a
small always-on machine at home (a mini PC or a Raspberry Pi 5 running Linux),
adds a timer as a second event source, and sends you two kinds of message:

- **The morning briefing**: today's calendar and the mail that matters since the last one. Code gathers the data; the model writes the text with no tools; code sends it, stripped of links.
- **Alerts**: sender and subject, when one of your `alert` rules fires. No model is involved. Each message alerts once.

Both go to one chat you own, on Telegram or Discord. The model never gets a
way to send anything: only Groot's own jobs post, to that one chat, as plain
text with links removed and previews off.

Telegram and Discord are free, but their servers see the text. Briefings
contain your schedule and mail subjects, so keep the chat private.

## 1. Pick a channel

**Telegram** (recommended: a private chat with your own bot, pushed to your phone):

1. In Telegram, message **@BotFather**, send `/newbot`, and copy the token it gives you.
2. Open a chat with your new bot and send it any message.
3. Find your chat id. Open
   `https://api.telegram.org/bot<token>/getUpdates` in a browser and copy
   `"chat":{"id": ...}`.
4. In `.env`:

   ```sh
   GROOT_NOTIFY_CHANNEL=telegram
   GROOT_TELEGRAM_BOT_TOKEN=<token>
   GROOT_TELEGRAM_CHAT_ID=<chat id>
   ```

The bot only sends to that chat id and never reads messages, so nobody else
can make it say anything.

**Discord** (a channel in a private server):

1. Create a server with only you in it, and a channel such as `#groot`.
2. Channel settings → Integrations → Webhooks → New Webhook → Copy Webhook URL.
3. In `.env`:

   ```sh
   GROOT_NOTIFY_CHANNEL=discord
   GROOT_DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/...
   ```

The webhook URL is a secret: anyone holding it can post to that channel.
Turn on notifications for the channel in the Discord app.

Then check it: `uv run groot notify-test`.

## 2. The box

1. Install Docker, Node.js 22.13+, Claude Code and [Tailscale](https://tailscale.com/download/linux), and run `sudo tailscale up`. Install Tailscale on your phone and laptop too.
2. Turn on disk encryption (LUKS) when you install the OS: the box holds your tokens.
3. Clone this repo, copy `.env` from your laptop, and set `GROOT_GOOGLE_SOURCE=google`.
4. The model: on your subscription, set up OCP on the box the same way as on the laptop (docs/ocp.md: `deploy/ocp/setup.sh`, `claude setup-token`, `deploy/ocp/save-token.sh`) and keep `deploy/ocp/start.sh` running, for example in a `tmux` session. With API access instead, add `ANTHROPIC_API_KEY=...` to `.env`.

## 3. Start it

```sh
docker compose -f deploy/docker/compose.yaml up -d --build
docker compose -f deploy/docker/compose.yaml exec groot groot init
```

Move your files from the laptop's data directory into the container's volume
(`docker compose cp`, then fix ownership): `profile.md`, `rulebook.toml` and
`google-token.json`. Signing in to Google needs a browser, so do
`groot google-login` on the laptop and copy the token over.

For your phone and laptop to ask questions, give the service an HTTPS address
inside your tailnet. It still listens on 127.0.0.1 only:

```sh
sudo tailscale serve --bg --https=443 http://127.0.0.1:8765
tailscale serve status        # shows https://<box>.<tailnet>.ts.net
```

Never use `tailscale funnel`: that publishes to the internet.

## 4. Check it

```sh
groot notify-test                  # inside the container
groot run-job morning_briefing     # or from the laptop, once step 5 is done
groot run-job mail_alerts
```

The schedule is in `.env`: `GROOT_BRIEFING_TIME` (local, default 07:30) and
`GROOT_ALERT_INTERVAL_MINUTES` (default 10). A purge runs at 03:00 and deletes
alert records and proposed actions older than `GROOT_RETENTION_DAYS` (30). A
run missed while the box was down fires once when it comes back.

## 5. Point your clients at the box

**Laptop.** In the laptop's `.env` set
`GROOT_SERVICE_URL=https://<box>.<tailnet>.ts.net` and copy the box's
`api-token` into `~/.groot/api-token`. The helper's hotkeys now ask the box. You
can stop the laptop's launchd service.

**iPhone (Shortcuts).** New shortcut:

1. **Dictate Text** (or **Ask for Input**).
2. **Get Contents of URL**: `https://<box>.<tailnet>.ts.net/events`, method POST, header `Authorization: Bearer <api-token>`, JSON body `text` = the dictated text, `client` = `phone`.
3. **Get Dictionary Value** `answer`, then **Show Result**.

The token sits in the shortcut, so don't share it. Rotate it by deleting
`api-token` and running `groot init`.

## The done test

`groot stats` prints how many days in a row a briefing went out with at least
one item your rulebook surfaced. Done is 14, with no manual fixes.
