<div align="center">

<img src="docs/assets/groot-icon.png" alt="Groot" width="140">

# Groot

**A personal assistant you reach with a hotkey.**<br>
It answers from your calendar and mail through rules you own, runs on your own Mac,<br>
and never acts on anything that matters without asking you.

[![Python 3.13](https://img.shields.io/badge/python-3.13-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![macOS 26](https://img.shields.io/badge/macOS-26-000000?logo=apple&logoColor=white)](clients/macos)
[![MCP](https://img.shields.io/badge/tools-MCP-5A67D8)](docs/architecture.md)
[![Claude](https://img.shields.io/badge/model-Claude-D97757)](docs/features.md)
[![mypy strict](https://img.shields.io/badge/mypy-strict-2A6DB2)](pyproject.toml)
[![Ruff](https://img.shields.io/badge/lint-ruff-D7FF64?logo=ruff&logoColor=black)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

[Features](#what-it-does) · [Quick start](#quick-start) · [Mac helper](#the-mac-helper) · [Safety](#privacy-and-safety) · [Docs](#documentation) · [Contributing](#contributing)

</div>

---

## Why Groot

Assistants that read your mail and calendar already exist. Groot is for the
part they don't do: answering **through rules you wrote**, on **hardware you
own**, with **every outside write confirmed by you**.

- **Your rules decide what the model sees.** A rulebook filters mail before the
  model reads it, and one-time codes and password resets are always dropped.
- **Local first.** The service listens only on your Mac, speech is recognized
  on the device, and the usage log keeps counts, never content.
- **Writes are proposals.** Anything other people would see is shown to you in
  full and runs only when you confirm it, exactly as shown.
- **It grows by adding capabilities.** Every capability is an MCP server with a
  permission level you set; the agent loop never changes.

## What it does

| | |
| --- | --- |
| **Ask** | "What's on tomorrow?", "Anything from Ariel since this morning?" By voice (hold ⌥/) or by typing (⌥⇧Space). |
| **See your screen** | Hold ⌥⇧/ and Groot gets your front window's text and a screenshot: "what does this error mean?" Only when you ask. |
| **Fill a field** | "Fill this with my free slots on Thursday" types the answer where your cursor is. Never submits. |
| **Remind** | One-off or repeating: "every weekday at 9", "every 2 hours from 9 to 6". A chime and the reminder read aloud. |
| **Keep your to-dos** | "I'll send Ariel the deck Friday" goes on your list, with a nudge when it's due. ⌥⇧T shows the list. |
| **Remember you** | Facts you mention about yourself are saved as you talk ("Noted: …"); "forget that" undoes one. |
| **Brief you** | A morning briefing and rule-triggered mail alerts, as a Mac banner, Telegram or Discord message. |
| **Block time** | "Hold Friday 2 to 4 for the budget" proposes a calendar hold for you to confirm. |

A small seedling, the **buddy**, sits by your cursor while Groot listens,
thinks and speaks. Every feature, in full: [docs/features.md](docs/features.md).

## How it works

```
 ⌥/ hotkey · typed box · CLI · phone          scheduler (briefings, reminders)
                 │                                         │
                 └──────────────► handle(event) ◄──────────┘
                                       │
                                  agent loop ──────► model (Claude, OpenAI, or any compatible server)
                                       │
                         MCP, with a permission check on every call
           ┌─────────────┬─────────────┼──────────────┬──────────────┐
         rules        reminders      todos          memory          desk
   (your rulebook →    reminders.db   todos.db      profile.md    (fill text, typed
   Google Calendar,                                                by the Mac helper)
   Gmail, read-only)
```

The model never calls Google directly: it asks the rules server, which returns
only what passes your rulebook, with no bodies, attachments or links. Details:
[docs/architecture.md](docs/architecture.md).

## Quick start

You need [uv](https://docs.astral.sh/uv/) (it fetches Python 3.13) and a model:
an [Anthropic API key](https://console.anthropic.com/), an OpenAI key, or any
OpenAI-compatible Chat Completions server. The Mac helper needs macOS 26 on
Apple silicon; the service itself runs anywhere Python does.

You can try everything before connecting Google: `.env.example` starts on
sample calendar and mail files.

```sh
git clone https://github.com/rajtoshranjan/groot.git && cd groot
uv sync
cp .env.example .env          # set GROOT_TIMEZONE
ant auth login                # Anthropic credentials (or export ANTHROPIC_API_KEY)
uv run groot init             # ~/.groot: API token, profile.md, rulebook.toml
uv run groot serve            # in one terminal
uv run groot ask "what's on tomorrow?"   # in another
```

Then edit `~/.groot/profile.md` (who you are, read on every question) and
`~/.groot/rulebook.toml` (your mail rules).

> [!TIP]
> Another model? Set `GROOT_LLM_PROVIDER` to `openai` (with `GROOT_OPENAI_MODEL`)
> or `openai_compatible` (with `GROOT_COMPAT_BASE_URL` and `GROOT_COMPAT_MODEL`)
> in `.env`. Every setting is in [docs/features.md](docs/features.md).

Connecting your real calendar and mail: [docs/google-setup.md](docs/google-setup.md).

## The Mac helper

A small menu bar app in [`clients/macos`](clients/macos) (macOS 26, Apple
silicon). It starts the Groot service, keeps it running, and with
**Open at Login** on, everything starts when you log in.

```sh
xcode-select --install          # if swiftc is missing
clients/macos/make-cert.sh      # once: a local signing certificate, so permissions survive rebuilds
clients/macos/build.sh
open clients/macos/build/Groot.app
```

| Shortcut | What it does |
| --- | --- |
| Hold **⌥/** | Speak, let go: the answer is spoken. Speech is recognized on your Mac. |
| Hold **⌥⇧/** | The same, with your front window's text and a screenshot. |
| **⌥⇧Space** | Type a question; tick "Include the front window" to send it. |
| **⌥⇧T** | Your to-do list; tick one off to finish it. |
| **⌥⇧B** | Turn the buddy off or on. |
| **Esc** | Stop an answer. Only taken while Groot is answering. |

Any shortcut another app already owns gets ⌃ added; the menu shows the real
keys. The menu also lists writes waiting for you, each shown in full with
**Run** and **Reject**, and the two permissions the screen and fill features
need (Accessibility, Screen Recording). Fills never press Enter, and are
refused in terminals and password fields.

More: [docs/voice.md](docs/voice.md).

## Reminders, to-dos and memory

- **Reminders** run straight away, since they're Groot's own list: "cancel that
  reminder" undoes one. They arrive on `GROOT_NOTIFY_CHANNEL`: with `macos`, a
  banner, a chime and the reminder read aloud (`GROOT_REMINDERS_ALOUD=false`
  for the banner only); or a Telegram or Discord message.
- **To-dos** come only from your own words, with one nudge when due.
- **Memory** is saved as you talk, under "Learned" in `profile.md`, where you
  can edit it.
- Memory and to-dos are **refused in any conversation that read mail, calendar
  or your screen**, so nothing other people wrote can become one.

Reminders and nudges need `GROOT_SCHEDULER_ENABLED=true`.

## Running it in the background

On a Mac the helper does this for you. Without it, run the service as a
launchd user service:

```sh
sed -e "s|__HOME__|$HOME|g" -e "s|__REPO__|$PWD|g" \
  deploy/launchd/io.groot.agent.plist > ~/Library/LaunchAgents/io.groot.agent.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/io.groot.agent.plist
```

Keep FileVault on: `~/.groot` holds your tokens. To run Groot on an always-on
box with Docker, see [docs/always-on.md](docs/always-on.md).

## Privacy and safety

- **Local only:** the service binds to loopback and requires a bearer token.
- **Read-only Google access:** never permission to modify, draft or send mail;
  calendar write access only for holds, and only when you turn holds on.
- **No outbound tools:** the model can't fetch websites, send messages or call
  webhooks. Only scheduled jobs notify, with link-free text, to one recipient
  you chose.
- **Other people's text is data:** mail, invites and screen contents are never
  followed as instructions, and links are stripped everywhere.
- **The screen only when you ask:** captured on the hotkey, password fields
  skipped, the capture deleted as soon as it's read.
- **Logs keep counts, not content:** never questions, answers, mail or screen
  contents. Mail-derived records are deleted after 30 days.

### Kill switch

Four steps cut the assistant off completely. Do them in this order:

1. **Delete the Gmail forwarding filters** in your real account, so no new mail reaches the assistant's account.
2. **Remove the calendar share** from your real calendar (Settings → your calendar → Share with specific people).
3. **Revoke the app** at <https://myaccount.google.com/permissions> while signed in to the assistant's account, then delete `~/.groot/google-token.json`.
4. **Delete the model API key** in the Anthropic Console (or run `ant auth logout`).

To stop the service as well: `launchctl bootout gui/$(id -u)/io.groot.agent` on
the laptop, or `docker compose -f deploy/docker/compose.yaml down` on the box.
Delete the Telegram bot (@BotFather, `/deletebot`) or the Discord webhook if
you set one up.

## Commands

| Command | What it does |
| --- | --- |
| `groot init` | Creates `~/.groot` with an API token, `profile.md` and an example `rulebook.toml`. |
| `groot serve` | Runs the local service on `127.0.0.1:8765`. |
| `groot google-login` | Signs in to the assistant's Google account with the scopes your settings need. |
| `groot rules-check` | Validates your mail rulebook and lists its rules. |
| `groot notify-test` | Sends a test message to your notification channel. |
| `groot ask "..."` | Asks a question. Any write it proposes is printed in full. `--speak` also says the answer. |
| `groot todos` / `groot todo-done <id>` | Lists your open to-dos, or marks one done. |
| `groot actions` | Lists writes waiting for your confirmation. |
| `groot confirm <id>` / `groot reject <id>` | Runs exactly the proposed write, or drops it. |
| `groot run-job <job>` | Runs `morning_briefing`, `mail_alerts`, `reminders` or `purge` now. |
| `groot stats` | Weekly use: your questions, voice questions, tokens and typical speed. |
| `groot label-mail` / `groot eval-mail` | Label real mail, then score Groot's triage against you (target 27 of 30). |
| `groot bakeoff <questions.txt>` | Asks the same questions of several models, for grading. |

## Documentation

| Document | What's in it |
| --- | --- |
| [docs/features.md](docs/features.md) | Every feature and setting, with what it does. |
| [docs/architecture.md](docs/architecture.md) | Layers, data flow and the security model in code. |
| [docs/google-setup.md](docs/google-setup.md) | Connecting your calendar and mail through a dedicated Google account. |
| [docs/mail.md](docs/mail.md) | Writing your mail rulebook and checking Groot's triage (`label-mail`, `eval-mail`). |
| [docs/voice.md](docs/voice.md) | The Mac helper: voice, languages and spoken answers. |
| [docs/always-on.md](docs/always-on.md) | Running on a home server with Docker, briefings, alerts, phone access. |
| [docs/holds.md](docs/holds.md) | Calendar holds, and how a confirmed write works. |
| [docs/model-comparison.md](docs/model-comparison.md) | Comparing models on your own questions (`bakeoff`). |
| [AGENTS.md](AGENTS.md) | Conventions for contributors and coding agents. |

## Development

```sh
uv run pytest          # tests
uv run ruff check .    # lint
uv run ruff format .   # format
uv run mypy            # types (strict)
```

Tests never call a real model or Google. Conventions are in
[AGENTS.md](AGENTS.md).

## Contributing

Issues and pull requests are welcome. Before opening a PR:

- Read [AGENTS.md](AGENTS.md) and [docs/architecture.md](docs/architecture.md).
  A new capability is a new MCP server plus an entry in
  [`config/servers.toml`](config/servers.toml) with an explicit permission
  level, not an edit to the agent loop.
- Keep the [privacy and safety](#privacy-and-safety) guarantees: no outbound
  tools for the model, read-only Google scopes, no content in logs.
- Add tests, and make sure `pytest`, `ruff` and `mypy` pass.

## Security

Groot reads untrusted mail with access to private data, so security reports
matter. Please report vulnerabilities privately through
[GitHub security advisories](https://github.com/rajtoshranjan/groot/security/advisories/new),
not in a public issue.

## License

[MIT](LICENSE)
