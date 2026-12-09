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

## Phases

| Phase | Guide | What you run |
| --- | --- | --- |
| 0 · Shadow week | [docs/phase-0-shadow-week.md](docs/phase-0-shadow-week.md) | nothing yet: a log and a decision |
| 1 · Calendar | [docs/google-setup.md](docs/google-setup.md), [docs/phase-1-model-comparison.md](docs/phase-1-model-comparison.md) | `google-login`, `ask`, `bakeoff` |
| 2 · Mail and rulebook | [docs/phase-2-mail.md](docs/phase-2-mail.md) | `rules-check`, `label-mail`, `eval-mail`, `stats` |
| 3 · Voice | [docs/phase-3-voice.md](docs/phase-3-voice.md) | `talk` (one hotkey, answers aloud) |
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
| `groot ask "..."` | Asks a question. Any write it proposes is printed in full. |
| `groot talk` | Listens, then answers aloud. Speech is recognised on this Mac. |
| `groot only-here` | Flags the last answer as one your existing assistant couldn't have given. |
| `groot actions` | Lists writes waiting for your confirmation. |
| `groot confirm <id>` / `groot reject <id>` | Runs exactly the proposed write, or drops it. |
| `groot run-job <job>` | Runs `morning_briefing`, `mail_alerts` or `purge` now. |
| `groot stats` | Weekly uses, voice uses, "only here" flags, the Gate 2 verdict and the briefing streak. |
| `groot label-mail` / `groot eval-mail` | Label real mail, then score Groot's triage against you (target 27 of 30). |
| `groot bakeoff <questions.txt>` | Asks the same questions of several models, for grading. |

## Hotkeys (Raycast)

The scripts run this repo's own `.venv/bin/groot` (from `uv sync`), so nothing
is installed globally. Keep the service running (`uv run groot serve`, plus
`deploy/ocp/start.sh` if you use OCP).

In Raycast, open **Settings → Extensions → + → Add Script Directory** and add
`clients/raycast`. Assign hotkeys to **Ask Groot** (type) and **Talk to Groot**
(speak; needs `uv sync --extra voice`, see
[docs/phase-3-voice.md](docs/phase-3-voice.md)), and **Groot: Only Here**.
**Pending Actions** and **Confirm Action** are there for Phase 5.

## Run it in the background

On the laptop (Phases 1–3):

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
