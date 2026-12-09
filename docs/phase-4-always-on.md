# Phase 4: the always-on box, briefings and alerts

A sleeping laptop can't brief you at 7:30. This phase moves the service to a
small always-on machine at home (a mini PC or a Raspberry Pi 5 running Linux),
adds a timer as a second event source, and sends you two kinds of message:

- **The morning briefing**: today's calendar and the mail that matters since the last one. Code gathers the data; the model writes the text with no tools; code sends it, stripped of links.
- **Alerts**: sender and subject, when one of your `alert` rules fires. No model is involved. Each message alerts once.

Both go to one recipient: a private ntfy server on the box, which your phone
reaches over Tailscale. The model never gets a way to send anything.

## 1. The box

1. Install Docker and [Tailscale](https://tailscale.com/download/linux), and run `sudo tailscale up`. Install Tailscale on your phone and laptop too.
2. Turn on disk encryption (LUKS) when you install the OS: the box holds your tokens.
3. Clone this repo, then copy `.env` from your laptop and set:

   ```sh
   GROOT_GOOGLE_SOURCE=google
   GROOT_NTFY_TOPIC=briefings-<random letters>
   GROOT_NTFY_TOKEN=          # filled in at step 3
   ```

## 2. Phone access with `tailscale serve`

Both services bind to 127.0.0.1 only. `tailscale serve` gives them HTTPS
addresses visible only inside your tailnet:

```sh
sudo tailscale serve --bg --https=443  http://127.0.0.1:8765   # Groot
sudo tailscale serve --bg --https=8443 http://127.0.0.1:2586   # ntfy
tailscale serve status        # shows https://<box>.<tailnet>.ts.net
```

Never use `tailscale funnel`: that publishes to the internet.

## 3. Start it

```sh
export ANTHROPIC_API_KEY=...                                  # from the Anthropic Console
export NTFY_BASE_URL=https://<box>.<tailnet>.ts.net:8443
docker compose -f deploy/docker/compose.yaml up -d --build
docker compose -f deploy/docker/compose.yaml exec groot groot init
```

Move your files from the laptop's `~/.groot` into the container's volume
(`docker compose cp`, then fix ownership): `profile.md`, `rulebook.toml` and
`google-token.json`. Signing in to Google needs a browser, so do
`groot google-login` on the laptop and copy the token over.

Set up ntfy so only Groot can publish and only your phone can read:

```sh
alias ntfy='docker compose -f deploy/docker/compose.yaml exec ntfy ntfy'
ntfy user add --role=admin groot
ntfy token add groot                       # put the tk_... token in GROOT_NTFY_TOKEN
ntfy user add phone
ntfy access phone briefings-<random letters> read-only
docker compose -f deploy/docker/compose.yaml up -d   # pick up the token
```

In the ntfy phone app: Settings → add your server
(`https://<box>.<tailnet>.ts.net:8443`) with the `phone` user, then subscribe
to the topic. On iOS, ntfy.sh relays only a wake-up ping with a message id; the
text comes from your box.

## 4. Check it

```sh
groot run-job morning_briefing     # inside the container, or from the laptop below
groot run-job mail_alerts
```

The schedule is in `.env`: `GROOT_BRIEFING_TIME` (local, default 07:30) and
`GROOT_ALERT_INTERVAL_MINUTES` (default 10). A purge runs at 03:00 and deletes
alert records and proposed actions older than `GROOT_RETENTION_DAYS` (30). A
run missed while the box was down fires once when it comes back.

## 5. Point your clients at the box

**Laptop.** In the laptop's `.env` set
`GROOT_SERVICE_URL=https://<box>.<tailnet>.ts.net` and copy the box's
`api-token` into `~/.groot/api-token`. The Raycast hotkeys now ask the box. You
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
