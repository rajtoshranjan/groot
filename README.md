<p align="center"><img src="docs/assets/groot-icon.png" alt="Groot's seedling icon" width="160"></p>

# Groot

A personal assistant you reach with a hotkey. It answers questions about your
calendar and mail through rules and memory you own, briefs you in the morning,
and proposes calendar holds you confirm. It grows by adding capabilities, not
by rewriting itself.

The plan, phases and gates are in [scope.md](scope.md). How the code fits
together is in [docs/architecture.md](docs/architecture.md).

## Kill switch

Four steps cut the assistant off completely. Do them in this order:

1. **Delete the Gmail forwarding filters** in your real account, so no new mail reaches the assistant's account.
2. **Remove the calendar share** from your real calendar (Settings → your calendar → Share with specific people).
3. **Revoke the app** at <https://myaccount.google.com/permissions> while signed in to the assistant's account, then delete `~/.groot/google-token.json`.
4. **Delete the model API key** in the Anthropic Console (or run `ant auth logout`).

To stop the service as well: `launchctl bootout gui/$(id -u)/io.groot.agent` on the laptop, or `docker compose -f deploy/docker/compose.yaml down` on the box. Delete the Telegram bot (@BotFather, `/deletebot`) or the Discord webhook if you set one up.

## Quick start

You can try the whole path before Google is set up: `.env.example` starts on
fixture calendar and mail files.

```sh
uv sync
cp .env.example .env          # set GROOT_TIMEZONE
ant auth login                # Anthropic credentials (or export ANTHROPIC_API_KEY)
uv run groot init             # ~/.groot: API token, profile.md, rulebook.toml
uv run groot serve            # in one terminal
uv run groot ask "what's on tomorrow?"   # in another
```

Then edit `~/.groot/profile.md` (loaded on every request) and
`~/.groot/rulebook.toml` (your mail rules).

No API access? Run it on your Claude Pro/Max subscription through OCP instead
of `ant auth login`: see [docs/ocp.md](docs/ocp.md).

Every feature, with what it does: [docs/features.md](docs/features.md).

## Phases

| Phase | Guide | What you run |
| --- | --- | --- |
| 0 · Shadow week | [docs/phase-0-shadow-week.md](docs/phase-0-shadow-week.md) | nothing yet: a log and a decision |
| 1 · Calendar | [docs/google-setup.md](docs/google-setup.md), [docs/phase-1-model-comparison.md](docs/phase-1-model-comparison.md) | `google-login`, `ask`, `bakeoff` |
| 2 · Mail and rulebook | [docs/phase-2-mail.md](docs/phase-2-mail.md) | `rules-check`, `label-mail`, `eval-mail`, `stats` |
| 3 · Voice | [docs/phase-3-voice.md](docs/phase-3-voice.md) | the helper: hold ⌥/, speak, let go |
| 4 · Always-on, briefings | [docs/phase-4-always-on.md](docs/phase-4-always-on.md) | Docker on the box, `run-job` |
| 5 · Holds | [docs/phase-5-holds.md](docs/phase-5-holds.md) | `actions`, `confirm`, `reject` |

## Commands

| Command | What it does |
| --- | --- |
| `groot init` | Creates `~/.groot` with an API token, `profile.md` and an example `rulebook.toml`. |
| `groot serve` | Runs the local service on `127.0.0.1:8765`. |
| `groot google-login` | Signs in to the assistant's Google account with the scopes your settings need. |
| `groot rules-check` | Validates your mail rulebook and lists its rules. |
| `groot notify-test` | Sends a test message to your Telegram or Discord briefing chat. |
| `groot ask "..."` | Asks a question. Any write it proposes is printed in full. `--speak` also says the answer. |
| `groot only-here` | Flags the last answer as one your existing assistant couldn't have given. |
| `groot actions` | Lists writes waiting for your confirmation. |
| `groot confirm <id>` / `groot reject <id>` | Runs exactly the proposed write, or drops it. |
| `groot run-job <job>` | Runs `morning_briefing`, `mail_alerts`, `reminders` or `purge` now. |
| `groot stats` | Weekly uses, voice uses, "only here" flags, the Gate 2 verdict and the briefing streak. |
| `groot label-mail` / `groot eval-mail` | Label real mail, then score Groot's triage against you (target 27 of 30). |
| `groot bakeoff <questions.txt>` | Asks the same questions of several models, for grading. |

## Hotkeys and voice (the macOS helper)

A small menu bar app in `clients/macos` (macOS 26, Apple silicon). Build it
once; it stays in this folder:

```sh
xcode-select --install          # if `swiftc` is missing
clients/macos/make-cert.sh      # once: a local signing certificate, so permissions survive rebuilds
clients/macos/build.sh
open clients/macos/build/Groot.app
```

- **Hold ⌥/** (Option and the slash key), speak, let go: the answer is spoken. Speech is recognized
  by Apple, on this Mac.
- **Hold ⌥⇧/** to send your front window along (its text and a screenshot):
  "what does this error mean?", "reply to this with my Thursday slots".
- **"Fill this with…"** types the answer into the field you had focused when
  you pressed the hotkey. It never presses Enter or submits, and refuses
  terminals and password fields.
- **⌥⇧Space** opens a box for a typed question (tick "Include the front
  window" to send it); the answer shows in a window.
- **⌥⇧T** shows your to-do list; tick one off to finish it.
- **The buddy**, a small seedling by your cursor, appears while Groot listens,
  thinks or speaks, and hides when it's idle. **⌥⇧B** turns it off or back on.
- **Esc** stops an answer. It is only taken while Groot is answering.
- Any shortcut another app already owns gets ⌃ added; the menu shows the real keys.
- The menu bar icon lists writes waiting for you (holds), each shown in full
  with **Run** and **Reject**, plus **Open at Login** and the permissions the
  screen and fill features need (Accessibility, Screen Recording).

The helper also starts the Groot service and OCP (if you use it) and keeps
them running, so with **Open at Login** on, everything starts when you log in.
Details: [docs/phase-3-voice.md](docs/phase-3-voice.md).

## Reminders

"Remind me to call the bank tomorrow at 5" sets it straight away: reminders are
Groot's own list, so they need no confirmation ("cancel that reminder" undoes
one). They can repeat: "every weekday at 9", "every Monday and Thursday at
6:30", "every 2 hours from 9 to 6". Say "I'll send Ariel the deck Friday" and
it goes on your to-do list, with one nudge when it is due. Facts you tell it
about yourself are remembered as you talk ("Noted: …"; "forget that" undoes
one), but never in a conversation that read mail, calendar or your screen.
Holds still wait for your OK. When it is due, it arrives on the
channel in `GROOT_NOTIFY_CHANNEL`: with `macos`, a banner on this Mac, a chime
and the reminder read aloud (`GROOT_REMINDERS_ALOUD=false` for the banner
only); or a Telegram or Discord message. Reminders need `GROOT_SCHEDULER_ENABLED=true`.

## Run it in the background

On the laptop, the helper does this for you (above). Without the helper, run
the service as a launchd user service instead:

```sh
sed -e "s|__HOME__|$HOME|g" -e "s|__REPO__|$PWD|g" \
  deploy/launchd/io.groot.agent.plist > ~/Library/LaunchAgents/io.groot.agent.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/io.groot.agent.plist
```

Keep FileVault on: `~/.groot` holds your tokens. From Phase 4 it runs on an
always-on box with Docker: see [docs/phase-4-always-on.md](docs/phase-4-always-on.md).

## Development

```sh
uv run pytest          # tests
uv run ruff check .    # lint
uv run ruff format .   # format
uv run mypy            # types (strict)
```

Conventions for contributors and coding agents are in [AGENTS.md](AGENTS.md).
