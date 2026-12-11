# Groot: every feature

Groot is a personal assistant for one person. You ask it about your calendar
and mail by voice or by typing, it keeps your reminders and to-dos, remembers
what you tell it about yourself, can look at your front window and fill a field
for you when you ask, and it sends you briefings and alerts. It answers only through rules you own, runs on your own Mac (or a
box you own), and never acts on anything that matters without asking you.

Contents:
[Asking](#1-asking-groot) ·
[macOS helper](#2-the-macos-helper) ·
[Calendar](#3-calendar) ·
[Mail](#4-mail-and-your-rulebook) ·
[Reminders and to-dos](#5-reminders-and-to-dos) ·
[Holds](#6-calendar-holds) ·
[Memory](#7-memory-profilemd) ·
[Confirmations](#8-confirmations-writes-are-proposals) ·
[Briefings and alerts](#9-briefings-alerts-and-other-scheduled-jobs) ·
[Notifications](#10-notification-channels) ·
[Models](#11-ai-models) ·
[Google](#12-google-connection) ·
[Measuring](#13-measuring-whether-groot-is-worth-it) ·
[CLI](#14-command-line-groot) ·
[API](#15-http-api) ·
[Running it](#16-running-it) ·
[Data](#17-your-data) ·
[Safety](#18-safety-and-privacy) ·
[Settings](#19-every-setting) ·
[Extending](#20-extending-groot) ·
[Not built](#21-not-built-on-purpose-or-yet)

---

## 1. Asking Groot

| Feature | Description |
| --- | --- |
| **Voice questions** | Hold ⌥/ in the macOS helper, speak, let go. The answer is spoken back. |
| **Typed questions** | ⌥⇧Space opens a box. The answer appears in a window. Or run `groot ask "..."` in a terminal. |
| **Questions about your screen** | Hold ⌥⇧/ instead of ⌥/, or tick "Include the front window" in the typed box: the front window's text and a screenshot go with the question. Only when you ask. |
| **Filling a field** | "Fill this with my free slots on Thursday" types the answer into the field you had focused. Never submitted. |
| **Spoken answers from the terminal** | `groot ask --speak "..."` prints the answer and also says it aloud. |
| **Plain-language dates** | "Tomorrow", "Thursday", "since this morning" are worked out from the current date, time and your time zone, which are sent with every question. |
| **Follow-up questions** | Ask again within 5 minutes of an answer and Groot carries on the same conversation, by voice, typed or from the terminal: "What's on Friday?" then "And the second one?" Start with "new question" (or "new topic") to start fresh; saying only that just clears the conversation. **New Conversation** in the helper's menu, `groot new-conversation` and `groot ask --new` do the same. A conversation also starts fresh after 10 questions, after an answer that didn't finish, and when the service restarts. `GROOT_CONVERSATION_MINUTES` sets the window; 0 turns follow-ups off. |
| **Never guesses** | The model must look things up with its tools. If the tools can't answer, it says so plainly. |
| **Short, plain answers** | Plain text, no markdown, in as few lines as the question needs. |
| **Clear fallbacks** | If the model refuses, runs too long or can't finish within its tool-call limit (`GROOT_MAX_TOOL_ROUNDS`, default 8), you get a plain sentence saying so instead of nothing. |
| **Any client** | The helper, the CLI and an iPhone Shortcut all send the same event to the same service. Each is labelled (`voice`, `helper`, `cli`, `phone`) in the usage log. |

## 2. The macOS helper

A small menu bar app in `clients/macos` (macOS 26, Apple silicon). It has no
window and no Dock icon, and it holds none of Groot's logic: every action is a
`groot` command run from this repo.

| Feature | Description |
| --- | --- |
| **Hold to talk (⌥/)** | Listens only while you hold the keys. If another app owns ⌥/, it uses ⌃⌥/. The menu shows which one it got. |
| **Talk about your screen (⌥⇧/)** | The same, and the front window is captured the moment you press: its text (password fields skipped) and a screenshot. |
| **Shortcuts** | ⌥⇧T to-do list, ⌥⇧B buddy, Esc stops an answer. Any that another app owns gets ⌃ added; the menu shows the real keys. Hotkeys go through Carbon, so no other key you press is ever seen. |
| **On-device speech recognition** | Apple's speech recognizer runs on your Mac. Your voice never leaves it; only the recognized text goes to Groot. It takes well under a second and a few MB of memory. |
| **English and Hindi** | `GROOT_VOICE_LOCALE`: `en-IN` by default, `hi-IN` for Hindi (add Hindi under System Settings → Keyboard → Dictation → Languages first). The speech model downloads the first time it is used. |
| **Sounds** | "Tink" when it starts listening, "Pop" when you let go, "Basso" on an error. |
| **Status icon** | A waveform when idle, filled while listening, dots while working, a speaker while speaking, an exclamation mark on an error, a stop sign when stopped. |
| **The buddy (⌥⇧B)** | A small seedling (round body, two leaves, dot eyes) by your cursor, shown only while Groot is working: it lifts its leaves and pulses with your voice while listening, spins its leaves while thinking, talks while speaking, droops on an error and shrugs when stopped, then hides when Groot is idle. Clicks pass through it and it never takes focus. On by default; ⌥⇧B (or **Show Buddy While Working** in the menu) turns it off or on, and the choice is remembered. |
| **Ignores accidental taps** | A hold shorter than 0.3 seconds is dropped silently. |
| **"I didn't catch that"** | Said out loud when it heard nothing it could recognize. |
| **Stop an answer (Esc)** | Esc stops the answer while it is being worked out or spoken, and skips any fill. Esc is claimed only while Groot is answering, so other apps keep it the rest of the time. Holding the talk keys again also stops it and starts a new question. |
| **Spoken errors** | Problems are said out loud ("Groot could not answer…"), not hidden. |
| **Typed question box (⌥⇧Space)** | For when you can't talk. "Include the front window" sends the window that was in front when you pressed the keys; it is read only if you tick it. |
| **Fill the focused field** | When an answer comes with text to fill, the helper types it into the field you had focused when you pressed the hotkey: at the cursor, replacing any selection. It never presses Enter, Tab or any key, so you see it before anything is sent, and ⌘Z undoes it. |
| **Fill safety** | Refused in terminals (Terminal, iTerm2, Ghostty, Warp, kitty, Alacritty, WezTerm) and password fields. Line breaks are kept only in multi-line fields, and never in code editors with built-in terminals (VS Code, Cursor, Zed, Xcode, JetBrains). If the field lost focus, the text is copied instead. Apps that refuse typed text get it through their own Edit > Paste item, and your clipboard is put back. |
| **History…** | A menu item: what Groot changed in the last 24 hours, in a window. |
| **To-do list (⌥⇧T)** | A small panel with your open to-dos, overdue in red, each with a box to tick it off. Esc closes it. |
| **Permissions** | The menu shows Accessibility (fill, window text) and Screen Recording (screenshot) as granted, or **Grant…**. Without them everything else still works. |
| **Stable signing** | `clients/macos/make-cert.sh` creates a "Groot Local" signing certificate once, in your login keychain; builds signed with it keep their permissions. Without it the build is signed ad hoc and macOS asks again after each build. |
| **Icon** | The app icon is the buddy's own seedling, rendered by `clients/macos/make-icon.sh` into `clients/macos/AppIcon.icns`, plus `docs/assets/groot-icon.png` (1024 × 1024) and `docs/assets/groot-social.png` (1280 × 640, GitHub's social preview). |
| **Fill self-test** | `Groot.app/Contents/MacOS/Groot --self-test` checks the fill rules above without any app. |
| **New Conversation** | A menu item: the next question starts fresh instead of following up on the last answer. |
| **Pending writes in the menu** | The menu bar shows how many writes are waiting. Each one is shown in full (tool, permission, every argument) with **Run**, **Reject** or **Later**. |
| **"Only Groot could answer that"** | A menu item that flags the last answer as one your other assistants couldn't have given (counted in `groot stats`). |
| **Starts everything** | At launch it starts the Groot service, and OCP when Groot uses it, unless they already run. Their status shows in the menu. |
| **Keeps them running** | Restarts the service or OCP if it stops. After three quick failures it stops trying and says so in the menu, with the log file to check. |
| **Clean quit** | **Quit Groot** stops what the helper started. |
| **Open at Login** | A menu toggle. With it on, logging in to your Mac starts the helper, the service and OCP. |
| **Logs** | `.groot/logs/serve.log` and `.ocp/ocp.log`, readable only by you. |
| **Self-test** | `Groot.app/Contents/MacOS/Groot --transcribe <audio file> [locale]` transcribes a file without the microphone and prints the time taken. |
| **Built in the repo** | `clients/macos/build.sh` builds `clients/macos/build/Groot.app` (ignored by git). It records where `node` and `claude` are, since apps opened at login get a bare `PATH`. Rebuild after moving the repo or those tools. |

## 3. Calendar

| Feature | Description |
| --- | --- |
| **What's on** | "What's on tomorrow?" lists events in any range of up to 62 days (`rules__schedule`). |
| **Find events** | "When is the design review?" searches titles, attendees and locations (`rules__find_events`). |
| **Built-in calendar rules** | Cancelled events and events you declined are dropped before the model sees them. Groot tells the model how many each rule hid. |
| **Only safe fields** | The model sees title, time, location, other attendees and your response. Never descriptions, attachments, video-call codes or links. |
| **Local times** | All times are shown in your time zone (`GROOT_TIMEZONE`). |
| **Which calendar** | `GROOT_GOOGLE_CALENDAR_ID`, usually your own address, shared with the assistant's Google account. |
| **Sample data** | With `GROOT_GOOGLE_SOURCE=fixture` (the default) it answers from `config/fixtures/calendar.json`, shifted to the current week, so you can try everything before connecting Google. |

## 4. Mail and your rulebook

| Feature | Description |
| --- | --- |
| **Mail questions** | "Anything from Ariel since this morning?" looks back up to 14 days, at most 50 messages (`rules__mail_digest`). |
| **Your rulebook** | `~/.groot/rulebook.toml` (an example comes with `groot init`). Each rule matches by sender (exact address or `@domain`), words in the subject, or Gmail labels. All the matchers you set must match. |
| **Rule actions** | `ignore` (the model never sees it), `surface` (always mention it), `alert` (mention it, and notify you right away). |
| **First match wins** | Rules run in file order. Mail no rule matches is left for the model to judge. |
| **Edits apply at once** | The rulebook is re-read on every question; no restart needed. |
| **`groot rules-check`** | Validates the rulebook and lists every rule in order. |
| **Safety rule first** | Verification codes, one-time passwords, password resets, sign-in codes and 2FA messages are always dropped, whatever your rules say. |
| **How the model judges** | Unmatched mail is mentioned only if it needs your action, a decision or a reply, changes your plans, or comes from someone named in your profile. Automated notices, receipts, marketing and FYI threads usually aren't. |
| **Only safe fields** | Sender, subject, time and a 280-character snippet, with links removed. Never bodies, attachments, links or labels. |
| **Hidden counts** | Answers can say how many messages each rule hid. |
| **On/off** | `GROOT_MAIL_ENABLED` (on by default). |

## 5. Reminders and to-dos

| Feature | Description |
| --- | --- |
| **Set by asking** | "Remind me to call the bank tomorrow at 5" sets it straight away. No confirmation: reminders are Groot's own list on your Mac. |
| **Repeating reminders** | "Every weekday at 9", "every day at 7", "every Monday and Thursday at 18:30", "every 30 minutes", "every 2 hours". Daily and weekly ones keep their time across daylight-saving changes. Intervals are at least 15 minutes. |
| **A window for intervals** | "Every 2 hours from 9 to 6" fires only inside that window each day; a window can run past midnight. Without one, an interval fires around the clock. |
| **Until** | "…until Friday" ends a repeating reminder after that day. Cancelling one ends the whole series. |
| **Missed while asleep** | A repeat missed while the Mac slept fires once on wake, then carries on at its next time. |
| **To-dos from what you say** | "I'll send Ariel the deck Friday" goes on your to-do list, with a due time only if you gave one. Only from your own words: refused in a conversation that read mail, calendar or your screen. |
| **To-do nudges** | One nudge ("To-do: …", spoken on the Mac like reminders) when a to-do is due. Overdue ones stay at the top of the list. |
| **Managing to-dos** | "What's on my list?", "I sent the deck" (done), "drop the deck one" (removed), or the ⌥⇧T panel, or `groot todos` and `groot todo-done <id>`. Done to-dos are deleted after `GROOT_RETENTION_DAYS`. |
| **List and cancel** | "What reminders do I have?" and "Cancel that reminder" work the same way. |
| **Limits** | Up to 200 characters, links removed. Not in the past, at most a year ahead, accurate to the minute. |
| **Banner** | When due, a macOS notification titled "Reminder" (with the `macos` channel). |
| **Chime and voice** | It also plays a chime and says "Reminder: …" aloud in your chosen voice. Turn speaking off with `GROOT_REMINDERS_ALOUD=false`. Only reminders are spoken, never mail. |
| **On your phone** | With the Telegram or Discord channel, reminders arrive there instead. |
| **Exactly once** | Each reminder is sent once. If sending fails, it is retried the next minute. |
| **Checked every minute** | Reminders and to-do nudges need `GROOT_SCHEDULER_ENABLED=true` and a notification channel. Empty checks leave nothing in the usage log. |
| **Cleaned up** | Delivered reminders are deleted after `GROOT_RETENTION_DAYS`. |

## 6. Calendar holds

| Feature | Description |
| --- | --- |
| **Block time** | "Hold Friday 2 to 4 for the budget" proposes a "Hold: …" event that you confirm. |
| **List and remove** | "What holds do I have?" and "Remove that hold". Removal is also a proposal. |
| **Only Groot's own events** | Every hold carries a marker. Groot refuses to change or delete any event without it. |
| **Limits** | At most 12 hours long, title up to 100 characters (links removed), not more than 5 minutes in the past. |
| **No invitations** | Holds are created with notifications off, so nobody gets an email. |
| **Opt in** | Off unless `GROOT_HOLDS_ENABLED=true`. `GROOT_HOLDS_CALENDAR_ID` sets which calendar. Turning it on asks Google for calendar write access, for that use only. |

## 7. Memory (`profile.md`)

| Feature | Description |
| --- | --- |
| **Your profile** | `~/.groot/profile.md`: who you are, your people and your preferences. You write it; it is read on every question, briefing and triage. |
| **Remembers as you talk** | When you state a lasting fact about yourself, your people, places, habits or preferences ("Ariel is my manager"), Groot saves it under "Learned", dated, and the answer says "Noted: …". No confirmation. |
| **Forget and list** | "Forget that Ariel is my manager" removes the closest learned fact; "what do you remember about me?" lists them. What you wrote yourself in `profile.md` is never changed. |
| **Only from you** | It only remembers facts you state yourself, up to 300 characters, links removed, never the same fact twice, at most 200 learned facts. |
| **Others' text can never become memory** | Once a conversation has read mail, calendar or your screen, every memory tool is refused outright. |

## 8. Confirmations (writes are proposals)

| Feature | Description |
| --- | --- |
| **Confirmed writes** | Anything that changes things other people can see (holds) becomes a proposal. Nothing runs until you say so. |
| **Shown in full** | Every proposal lists the tool, its permission level and every argument. |
| **Run exactly as shown** | Confirming runs the stored call exactly; the model is not asked again. |
| **Where to confirm** | The helper's menu (**Run** / **Reject**), or `groot actions`, `groot confirm <id>` (`--yes` skips the prompt), `groot reject <id>`. |
| **Expiry** | Unconfirmed proposals expire after `GROOT_ACTION_TTL_MINUTES` (30). |
| **Re-checked when you confirm** | It refuses if the tool has gone, its permission level has changed, or the proposal expired. Two confirmations at once can't both run. |
| **History** | `groot history` (or **History…** in the helper's menu) lists everything Groot changed, oldest first: reminders set or cancelled, to-dos added, ticked off or removed, facts remembered or forgotten, fields typed into, and holds you confirmed. `--days N` looks back up to `GROOT_RETENTION_DAYS`; the menu shows the last 24 hours. |
| **History keeps no text** | For writes that ran without asking, Groot logs only the kind of change, when, and the id of what changed. The text is looked up live, so a reminder you cancelled, a to-do you finished or a fact you made Groot forget shows as "(no longer listed)": forgetting really forgets. Fills show only "Typed into a field". Confirmed holds show what ran, from the proposal you confirmed. Entries are deleted after `GROOT_RETENTION_DAYS`. |
| **Permission levels** | `read`, `private_write` (Groot's own local data: reminders, to-dos, memory) and `local_input` (text the helper types into your focused field, never submitted) run straight away. `reversible_write` and `irreversible_write` need confirmation. `physical` (devices) needs confirmation and is refused after reading other people's text. Memory and to-dos are also refused after reading other people's text. |

## 9. Briefings, alerts and other scheduled jobs

All need `GROOT_SCHEDULER_ENABLED=true`. Any job can be run now with
`groot run-job <job>`.

| Feature | Description |
| --- | --- |
| **Morning briefing** | Daily at `GROOT_BRIEFING_TIME` (07:30; empty turns it off): today's events in order, then the mail that matters. At most 15 lines, no links. |
| **Briefing is safe to write** | Groot gathers the data itself; the model that writes the text has no tools at all. |
| **Briefing covers the gap** | Mail since the last briefing that was sent (or the last day). |
| **Mail alerts** | Every `GROOT_ALERT_INTERVAL_MINUTES` (10; 0 turns it off): one notification per message an `alert` rule caught, sender and subject only, each message once. No model involved. |
| **Reminders** | Reminders and to-do nudges, checked every minute ([section 5](#5-reminders-and-to-dos)). |
| **Nightly clean-up** | At 03:00, deletes old alert records, old proposals and old history entries (after `GROOT_RETENTION_DAYS`). |
| **Sleep-friendly** | A run missed while the Mac slept fires once on wake, not once per missed run. A failing job never stops the others. |

## 10. Notification channels

Set with `GROOT_NOTIFY_CHANNEL`. Used only by jobs; the model can never send
anything. Every message has its links removed. `groot notify-test` sends a
test.

| Channel | Description |
| --- | --- |
| **`macos`** | A banner on the Mac running Groot. Reminders also chime and are spoken. |
| **`telegram`** | Free. A bot sends plain text to one chat you own, with link previews off. It never reads messages. |
| **`discord`** | Free. A webhook posts to one channel, with embeds off and no @mentions. |
| **`none`** | Nothing is sent. Briefings are still recorded as not sent. |

## 11. AI models

| Feature | Description |
| --- | --- |
| **Claude on your subscription (OCP)** | Uses your Claude Pro/Max plan through OCP, set up inside this repo (`deploy/ocp/`, [docs/ocp.md](ocp.md)). It runs on this Mac only, with all of Claude Code's own tools turned off and no conversation history saved. |
| **Anthropic API** | `GROOT_LLM_PROVIDER=anthropic`, default model `claude-opus-5-5`, with prompt caching and server-side fallback. Key from `ANTHROPIC_API_KEY` or `ant auth login`. |
| **OpenAI API** | `GROOT_LLM_PROVIDER=openai` with `GROOT_OPENAI_MODEL`. |
| **Any compatible server** | `openai_compatible` works with OCP, LM Studio, Ollama, vLLM or llama.cpp: plain http to this Mac, or https elsewhere. |
| **Effort** | `GROOT_EFFORT`: `low`, `medium` (default), `high`, `xhigh`, `max`. |
| **Model bakeoff** | `groot bakeoff questions.txt --providers anthropic,openai` asks every question of each model and writes a report with answers, speed, tokens and the tools used, ready to grade. Nothing it proposes can run. |

## 12. Google connection

| Feature | Description |
| --- | --- |
| **Assistant account** | Groot signs in as a separate Google account that you share your calendar with and forward mail to ([docs/google-setup.md](google-setup.md)). |
| **`groot google-login`** | A one-time sign-in in your browser, with only the access your settings need. |
| **Read-only by default** | Calendar and Gmail read-only. Calendar write access only when holds are on. Never permission to modify, draft or send mail. |
| **Google's official servers** | Talks to Google's own Calendar and Gmail MCP endpoints. |
| **Token kept apart** | Only the rules server process holds the Google token. It is refreshed automatically and stored readable only by you. |
| **Kill switch** | The README lists how to cut Groot off in a minute: remove the share and filters, revoke the app, delete the token. |

## 13. Measuring and tuning

| Feature | Description |
| --- | --- |
| **`groot stats`** | Week by week: questions you started, voice questions, follow-ups, tokens, typical speed. |
| **Label your mail** | `groot label-mail --days 7`: mark recent mail surface or ignore with one key each. |
| **Score the triage** | `groot eval-mail` compares Groot's picks with yours and shows every disagreement with its reason. Target: 27 of 30. |

## 14. Command line (`groot`)

| Command | What it does |
| --- | --- |
| `init` | Creates the data folder, API token, `profile.md` and an example `rulebook.toml`. |
| `serve` | Runs the service on `127.0.0.1:8765`. |
| `google-login` | Signs in to the assistant's Google account. |
| `rules-check` | Validates and lists your mail rules. |
| `notify-test` | Sends a test notification. |
| `ask "…"` | Asks a question (`--speak` to hear it, `--client` to label it, `--new` to start fresh instead of following up; `--screen <file>`, `--fill` and `--json` are for the helper). |
| `new-conversation` | Makes the next question start fresh. |
| `actions` | Lists pending writes (`--json` for the helper). |
| `confirm <id>` / `reject <id>` | Runs or drops a pending write. |
| `history` | What Groot changed (`--days N`, default 7; `--json`). |
| `todos` | Lists your open to-dos (`--json` for the helper). |
| `todo-done <id>` | Marks a to-do done. |
| `run-job <job>` | Runs `morning_briefing`, `mail_alerts`, `reminders` or `purge` now. |
| `stats` | Weekly usage (`--weeks N`). |
| `label-mail` / `eval-mail` | Label mail, then score triage. |
| `bakeoff <file>` | Compares models. |
| `client-settings` | Prints the settings the helper needs. |

## 15. HTTP API

Local only, and every route except `/health` needs the bearer token from
`~/.groot/api-token`.

| Route | What it does |
| --- | --- |
| `GET /health` | Is the service up. |
| `POST /events` | Ask a question (up to 4000 characters), optionally with a `screen` capture, `can_fill` and `new_conversation`. Returns the answer, any proposals and any `client_actions` (a fill). |
| `POST /conversation/reset` | The next question starts fresh. |
| `GET /actions` | Pending proposals. |
| `POST /actions/{id}/confirm` · `/reject` | Decide one. |
| `GET /history?days=N` | What Groot changed in the last N days (default 7, up to `GROOT_RETENTION_DAYS`). |
| `GET /todos` | Open to-dos. |
| `POST /todos/{id}/done` | Mark one done. |
| `POST /jobs/{job}/run` | Run a scheduled job now. |

## 16. Running it

| Way | Description |
| --- | --- |
| **The helper (recommended on a Mac)** | Starts and keeps the service and OCP running; with Open at Login, everything starts when you log in. |
| **launchd** | `deploy/launchd/io.groot.agent.plist` runs the service as a user service without the helper. |
| **Always-on box** | `deploy/docker/` runs Groot in Docker on a home server, with the scheduler on ([docs/always-on.md](always-on.md)). |
| **From your phone** | Through Tailscale (`tailscale serve`, never `funnel`) and an iPhone Shortcut. |
| **Everything in the repo** | OCP, its token and data live in `.ocp/`; the virtualenv in `.venv/`; the helper build in `clients/macos/build/`. Nothing is installed globally. |

## 17. Your data

In `GROOT_DATA_DIR` (`~/.groot` by default; this repo uses `.groot/`),
readable only by you.

| File | What's in it |
| --- | --- |
| `groot.db` | Usage log, pending proposals, history (kinds and ids only), alert records, briefing records. |
| `reminders.db` | Your reminders. |
| `todos.db` | Your to-dos. |
| `profile.md` | Your memory: what you wrote, then what Groot learned. |
| `rulebook.toml` | Your mail rules. |
| `api-token`, `google-token.json` | Secrets. |
| `mail-labels.jsonl`, `bakeoff-*.md` | Eval labels and bakeoff reports. |
| `logs/serve.log` | Service output when the helper runs it. |
| `tmp/` | A screen capture, for the moment between the helper writing it and `groot ask` reading it; deleted at once. |

The usage log keeps counts and ids only: never questions, answers, mail,
screen contents, fills, facts or to-dos (only whether a screen was sent and
whether a question was a follow-up).
Mail-derived records, proposals and history entries are deleted after
`GROOT_RETENTION_DAYS` (30).

## 18. Safety and privacy

- **Local only**: the service listens on this machine only and needs a bearer token.
- **No outbound tools**: the model can't fetch websites, send messages or call webhooks. Only jobs notify, with fixed text to one recipient you chose.
- **Rules before the model**: the model never calls Google directly. It asks the rules server, which returns only what passes your rules.
- **Other people's text is data**: invite titles and mail are never treated as instructions. Links are stripped everywhere.
- **Tainted conversations**: once a conversation reads mail, calendar or your screen, memory, to-dos and device actions are refused, for every follow-up too, until you say "new question".
- **Conversations stay in memory**: a conversation you can follow up on is held by the service for a few minutes and never written to disk; the usage log records only whether a question was a follow-up.
- **The screen only when you ask**: the front window is captured only when you press ⌥⇧/ or tick the box, never on its own. Password fields are skipped, and the capture file is deleted as soon as it is read.
- **Fills never submit**: typed at the cursor, no key pressed, terminals and password fields refused.
- **Your voice stays on your Mac**: speech is recognized on the device.
- **OCP locked down**: local only, Claude Code's own tools off, no cache, token kept out of process listings.
- **Secrets never echoed**: errors from Telegram, Discord or Google never include tokens.
- **Small tool processes**: tool servers get only Groot's own settings, nothing else from your environment.

## 19. Every setting

All in `.env` (see `.env.example`).

| Setting | Default | What it does |
| --- | --- | --- |
| `GROOT_TIMEZONE` | required | Your time zone, e.g. `Asia/Kolkata`. |
| `GROOT_HOST` / `GROOT_PORT` | `127.0.0.1` / `8765` | Where the service listens (local addresses only). |
| `GROOT_SERVICE_URL` | empty | Use a Groot on another machine (https). The helper then doesn't start a local one. |
| `GROOT_DATA_DIR` | `~/.groot` | Where your data lives. |
| `GROOT_SERVERS_FILE` | `config/servers.toml` | The tool server registry. |
| `GROOT_LLM_PROVIDER` | `anthropic` | `anthropic`, `openai` or `openai_compatible`. |
| `GROOT_ANTHROPIC_MODEL` | `claude-opus-5-5` | Anthropic model. |
| `GROOT_OPENAI_MODEL` | empty | OpenAI model (required for `openai`). |
| `GROOT_COMPAT_BASE_URL` | `http://127.0.0.1:3456/v1` | Compatible server (OCP by default). |
| `GROOT_COMPAT_MODEL` | `claude-opus-5-5` | Model on that server. |
| `GROOT_COMPAT_API_KEY` | empty | Its key, if it needs one. |
| `GROOT_EFFORT` | `medium` | How hard the model thinks. |
| `GROOT_MAX_TOOL_ROUNDS` | `8` | Tool-call rounds per question. |
| `GROOT_CONVERSATION_MINUTES` | `5` | How long after an answer a question follows up on it; 0 turns follow-ups off. |
| `GROOT_GOOGLE_SOURCE` | `fixture` | `google` for real data, `fixture` for samples. |
| `GROOT_FIXTURES_DIR` | `config/fixtures` | Sample data. |
| `GROOT_GOOGLE_CLIENT_ID` / `_SECRET` | empty | Google sign-in app. |
| `GROOT_GOOGLE_CALENDAR_ID` | `primary` | Calendar to read. |
| `GROOT_GOOGLE_REDIRECT_PORT` | `8766` | Sign-in callback port. |
| `GROOT_MAIL_ENABLED` | `true` | Mail on or off. |
| `GROOT_HOLDS_ENABLED` | `false` | Calendar holds on or off. |
| `GROOT_HOLDS_CALENDAR_ID` | `primary` | Calendar for holds. |
| `GROOT_ACTION_TTL_MINUTES` | `30` | How long proposals wait. |
| `GROOT_SCHEDULER_ENABLED` | `false` | Briefings, alerts and reminders on or off. |
| `GROOT_BRIEFING_TIME` | `07:30` | Briefing time; empty turns it off. |
| `GROOT_ALERT_INTERVAL_MINUTES` | `10` | Mail alert checks; 0 turns them off. |
| `GROOT_RETENTION_DAYS` | `30` | When old records are deleted. |
| `GROOT_NOTIFY_CHANNEL` | `none` | `macos`, `telegram`, `discord` or `none`. |
| `GROOT_REMINDERS_ALOUD` | `true` | Chime and speak reminders on the Mac. |
| `GROOT_TELEGRAM_BOT_TOKEN` / `_CHAT_ID` | empty | Telegram channel. |
| `GROOT_DISCORD_WEBHOOK_URL` | empty | Discord channel. |
| `GROOT_VOICE_LOCALE` | `en-IN` | Language you speak (`hi-IN` for Hindi). |
| `GROOT_VOICE_TTS_VOICE` | empty | Voice for answers and reminders, e.g. `Rishi`, `Lekha`. |

## 20. Extending Groot

| Feature | Description |
| --- | --- |
| **New capability = new MCP server** | Add an entry to `config/servers.toml` with its permission level. The agent loop never changes. |
| **Permission set by you** | A tool's level comes from the registry, never from the tool, so a new tool can't quietly gain power. Override per tool with `tool_permissions`. |
| **Hidden helper tools** | `internal_tools` are for Groot's own jobs and are never offered to the model. |
| **New model provider** | One adapter file plus one line in `llm/registry.py`. |
| **New notification channel** | One `Notifier` class plus one line in `notify/registry.py`. |

## 21. Not built (on purpose, or yet)

- Drafting or sending mail (Groot never gets permission to send).
- Clicking, pressing keys, submitting or otherwise controlling apps (filling one field is the only action), and devices.
- Looking at the screen on its own: always-on perception is out for good.
- Web browsing or fetching links.
- Reconnecting a crashed tool server without restarting the service.
