# Architecture

One local service sits between your triggers (a hotkey, a timer, your phone)
and your data. The agent loop knows only two things: a model, through a
neutral interface, and tools, through MCP. Everything else plugs into one of
those.

```
 helper / CLI / phone ─HTTP + bearer──▶ api/app.py ──▶ core/handler.py  handle(event)
 core/scheduler.py ───────TimerEvent────────────────────▶      │      │
                                                               │      └─▶ core/jobs/  briefing, alerts, reminders, purge
                                                               ▼                  │         │
                                                        agent/loop.py             │         └─▶ notify/ (macOS, Telegram, Discord)
                                                         │        │               │
                                     llm/base.py ◀───────┘        └──▶ tools/hub.py ◀┘
                                      │      │                          │ MCP (stdio)
                         llm/anthropic.py  llm/openai.py                ├──▶ servers/rules/   ← your rulebook
                                                                        │       │
                                                                        │       ▼  integrations/google/ ──MCP──▶ Google Calendar, Gmail
                                                                        ├──▶ servers/memory/  → profile.md
                                                                        ├──▶ servers/reminders/ → reminders.db
                                                                        ├──▶ servers/todos/  → todos.db
                                                                        └──▶ servers/desk/   (fill text, typed by the helper)
```

## Packages and what they own

| Package | Owns | Imports from groot |
| --- | --- | --- |
| `config.py`, `errors.py` | Settings and the error hierarchy | nothing |
| `domain/` | Shared concepts: `CalendarEvent`, `MailMessage`, verdicts, permission levels and the policy, text hygiene | config, errors |
| `llm/` | The neutral model interface, the Anthropic, OpenAI and OpenAI-compatible (OCP) adapters, the registry | config, errors, domain |
| `notify/` | The one outbound path (a macOS banner, or one fixed Telegram or Discord chat), used only by jobs | config, errors, domain |
| `tools/` | The server registry (`servers.toml`) and the MCP hub | domain, llm |
| `storage/` | SQLite schema and repositories: request log, pending actions, the write log, alerts, briefings | domain, llm |
| `memory/` | Reading `profile.md` | config |
| `agent/` | The loop, prompts, mail triage | domain, llm, tools, storage |
| `core/` | Events, `handle(event)`, jobs, the scheduler, action confirmation, evals | agent and everything below it |
| `integrations/` | Vendor clients: Google OAuth, Calendar MCP, Gmail MCP | domain, errors |
| `servers/` | First-party MCP servers (`rules`, `memory`, `reminders`, `todos`, `desk`), each runnable as `python -m` | domain, integrations |
| `voice/` | Speaking answers aloud with `say` for `groot ask --speak`; recognition lives in the helper | config, errors |
| `bootstrap.py` | Wiring everything together: the only composition root | everything above |
| `api/` | HTTP routes and bearer auth | core, bootstrap |
| `cli.py` | The `groot` command | anything |

Dependencies point down this table and never form a cycle. Vendor SDKs are
imported only in `llm/<vendor>.py` and `integrations/<vendor>/`, and the agent
loop never imports a server or an integration.

## A question, end to end

1. The hotkey runs `groot ask "..."`, which POSTs `{"text": ...}` to `/events` with the bearer token.
2. `handle(event)` stamps the current time in your zone. If the last answer came less than `GROOT_CONVERSATION_MINUTES` ago, it takes that conversation from `core/conversations.py` (in memory only) to follow up on; otherwise it loads `profile.md` and the loop starts a new one.
3. A new conversation opens a model session with a cacheable system prompt (instructions + profile) and the sorted tool list. The loop sends the question with the date, time, zone and whether a field can be filled. A follow-up adds it to the same session, which keeps its transcript and its taint.
4. For each tool call the loop asks `domain/permissions.decide`: reads run, writes become **proposals**, and some tools are denied outright after untrusted content.
5. The rules server queries its source (fixture or Google), maps results to narrow domain models (no descriptions, bodies or links), applies your rulebook and returns what passes.
6. An answer that finished is kept with its conversation for follow-ups; anything else drops it. The answer comes back as plain text, with any proposals listed in full. The request is logged with tools, tokens and latency, never the question or answer.

## Screen and fill, end to end

1. Holding ⌥⇧/ makes the helper note the focused field and capture the front
   window: its text through Accessibility (password fields skipped) and a
   screenshot through ScreenCaptureKit, into a file only the user can read.
2. It runs `groot ask --screen <file> --fill --json`. The CLI reads the file,
   deletes it and posts `screen` and `can_fill` with the question.
3. The loop starts the run tainted (`RunState(read_untrusted=True)`): memory and
   to-dos are refused. The screenshot goes to the model as an image and the text
   in an escaped `<screen>` block.
4. A `local_input` tool (`desk__fill_field`) runs without asking, only when
   `can_fill` is set. Its cleaned text comes back in `EventResult.client_actions`.
5. The CLI prints the result as one line before speaking; the helper types the
   fill into the noted field, at the cursor, without pressing any key. It
   refuses terminals and password fields (`FillRules` in the helper).

## A timer, end to end

`core/scheduler.py` fires `TimerEvent`s into the same `handle(event)`. Jobs
gather data in code through internal read tools (`rules__mail_scan`), triage
mail with the same `agent/triage.py` that `groot eval-mail` measures, and give the
model **no tools at all** when writing a briefing. Code then sends the text,
stripped of links, to the one recipient you configured. Mail alerts involve no
model: sender and subject, when an `alert` rule fires.

## A write, end to end

The model calls `rules__create_hold`. The registry says `reversible_write`, so
the loop stores a `PendingAction` with the exact arguments and tells the model
it has not run. You see it in full (`groot actions`) and run `groot confirm
<id>`. `core/actions.py` re-checks that the tool and its permission level are
unchanged, that a run tainted by mail isn't asking for a `clean_run_only` or
physical tool, and then runs exactly what was stored. Proposals expire after 30
minutes.

A write that runs without asking (`private_write`, `local_input`) goes into the
write log (`storage/writes.py`) as its tool, time and the id of what it changed,
never its text. `core/history.py` joins those ids with the reminders, to-dos and
facts listed right now, plus the proposals you confirmed, for `groot history`.

## How to grow it

**A new capability** (notes, home devices, any other system):
write an MCP server, in `servers/<name>/` if it's yours, then register it:

```toml
[servers.notes]
module = "groot.servers.notes"     # or command = "...", or url = "https://..."
permission = "read"
tool_permissions = { add_note = "reversible_write" }
untrusted_content = false          # true if results carry text others wrote
clean_run_only = false             # true to refuse it after untrusted content
internal_tools = []                # tools for Groot's jobs, hidden from the model
```

The loop doesn't change.

**A new trigger** (phone message, webhook): add a model to `core/events.py`,
add it to the `Event` union, and add a branch in `EventHandler.handle`.

**A new job**: implement `Job.run(now)` in `core/jobs/`, add its name to
`JobName`, wire it in `bootstrap.py` and give it a `Schedule`.

**A new model provider**: implement `BaseLLMProvider` and `LLMSession` in
`llm/<vendor>.py` and add one line to `llm/registry.py`.

**A new notification channel**: subclass `Notifier` in `notify/` and add it to
`notify/registry.py`. It must send to one fixed recipient.

**A new rule**: mail rules are data in `~/.groot/rulebook.toml` (check with
`groot rules-check`). Calendar rules are code in
`servers/rules/rulebook/calendar.py`, with a test.

**A new table**: append a migration to `MIGRATIONS` in `storage/database.py`.
Never edit one that has shipped.

## Security model in code

| Control | Where |
| --- | --- |
| Loopback only, bearer token | `config.py` (`_loopback_only`), `api/auth.py` |
| Permission levels enforced before every call | `domain/permissions.py`, `agent/loop.py` |
| Writes become proposals; confirmed actions run exactly as stored | `storage/actions.py`, `core/actions.py` |
| Memory, to-dos and physical tools refused after untrusted content | `RunState.read_untrusted`, `clean_run_only` in the registry |
| A run carrying the screen starts tainted; screen text cannot close its block | `agent/loop.py`, `agent/prompt.py` (`build_user_turn`) |
| Fills offered only to clients that can type, one per answer, never submitted | `local_input` in `domain/permissions.py`, `agent/loop.py`, `clients/macos/Sources/Fill.swift` |
| No raw fields reach the model | `domain/calendar.py`, `domain/mail.py` (`for_model`), `domain/text.py` |
| Safety rules drop OTPs and resets before your rules run | `servers/rules/rulebook/mail.py` (`SENSITIVE_SUBJECT`) |
| Read-only Google scopes; `calendar.events` only with holds on | `integrations/google/oauth.py` (`required_scopes`) |
| Holds touch only events Groot created | `integrations/google/calendar.py` (`HOLD_MARKER` checked before delete) |
| Google token held only by the rules server | the rules server runs as a child process |
| Child servers get only `GROOT_*` env vars | `tools/hub.py` (`client_target`) |
| No outbound tool for the model; briefings written without tools | `core/jobs/briefing.py`, `notify/` |
| No questions, answers or bodies in logs; mail-derived rows purged | `storage/database.py`, `core/jobs/purge.py` |
| History keeps kinds and ids, never text, so forgetting really forgets | `storage/writes.py` (`ref_of`), `core/history.py` |

## Not built, on purpose

- **Mail drafts.** They need access to your real account, which stays undecided (default: no).
- **Device control.** Later, as a separate server marked `physical`.
- **Reconnecting a crashed MCP server.** Restart the service.
