# Architecture

One local service sits between your triggers (a hotkey, a timer, a chat app)
and your data. The agent loop knows only two things: a model, through a
neutral interface, and tools, through MCP. Everything else plugs into one of
those.

```
 helper / CLI / phone ─HTTP + bearer──▶ api/app.py ──▶ core/handler.py  handle(event)
 integrations/discord/ ─▶ core/chat.py ─UserMessage─────▶      │      │
 integrations/iroh/ ──▶ core/devices.py   (your other devices: data, the conversation, the master, work)
 core/scheduler.py ───────TimerEvent────────────────────▶      │      │
                                                               │      └─▶ core/jobs/  briefing, alerts, heads-ups, reminders, made tools, learning, skills, purge
                                                               ▼                  │         │
                                                        agent/loop.py             │         └─▶ notify/ (macOS, Linux, Discord)
                                                         │        │               │
                                     llm/base.py ◀───────┘        └──▶ tools/hub.py ◀┘
                                      │      │                          │ MCP (stdio)
                         llm/anthropic.py  llm/openai.py                ├──▶ servers/rules/   ← your rulebook
                                                                        │       │
                                                                        │       ▼  integrations/google/ ──MCP──▶ google_calendar, gmail (registry, behind rules)
                                                                        ├──▶ servers/memory/  → profile.md
                                                                        ├──▶ servers/reminders/ → reminders.db
                                                                        ├──▶ servers/todos/  → todos.db
                                                                        ├──▶ servers/skills/ → skills.db, how things are done for you
                                                                        ├──▶ servers/workspace/ → workspace.db, confirmed CLI agents
                                                                        ├──▶ servers/whiteboard/ → board.db, drawn by the helper
                                                                        ├──▶ servers/pages/  ──servers/outbound.py──▶ the web, reading only
                                                                        ├──▶ servers/desk/   (fill text, typed by the helper)
                                                                        └──▶ servers/computer/ ──loopback──▶ the helper (steps on the Mac)

 Code the model writes:  agent/loop.py ──▶ agent/code.py ──▶ tools/sandbox.py ──each tool call──▶ back to agent/loop.py
 A tool Groot made:      agent/loop.py ──▶ agent/made.py ──▶ tools/sandbox.py ──each tool call──▶ back to agent/loop.py ──▶ servers/toolbox/ (the gate)
```

## Packages and what they own

| Package | Owns | Imports from groot |
| --- | --- | --- |
| `config.py`, `errors.py`, `machine.py` | Settings, the error hierarchy, and what kind of machine this is | nothing |
| `domain/` | Shared concepts: `CalendarEvent`, `MailMessage`, verdicts, permission levels and the policy, text hygiene, request timings, what a card on the board is made of and written in (`board/`), which web addresses a conversation may open by itself (`addresses.py`), what your devices tell each other (`devices.py`, `sync.py`, `signins.py`, `talk.py`), what you always allow (`approvals.py`), files sent with a question (`attachments.py`) | config, errors |
| `llm/` | The neutral model interface, the Anthropic, ChatGPT-plan, OpenAI and OpenAI-compatible (OCP) adapters, the ChatGPT sign-in, Claude Code and Codex run from their command lines (`agent_cli.py`), the registry | config, errors, domain, callback |
| `tools/` | The server registry (Groot's own `config/servers.toml` and yours in `~/.groot/servers.toml`), managing it (`manage.py`, for `groot mcp` and Settings), the one MCP connection (`connect.py`), what keeps a server you added from taking the others down (`link.py`), browser sign-in to servers you add (`oauth.py`), the hub, tools of a server that runs on another device (`known.py`, `elsewhere.py`), the servers you added as your devices share them (`shared.py`), and the sandbox for code the model writes (`sandbox.py`) | config, domain, llm, callback |
| `storage/` | SQLite schema and repositories: request log with stage timings, pending actions, the write log, alerts, briefings, what heads-ups told, the journal of what was asked and answered (its own `journal.db`), the conversation trace (its own `trace.db`, written on a background thread), what you always allow and what ran without a click (its own `approvals.db`), which rows and files your devices share (`synced.py`, `shared.py`) and how two copies become the same (`sync.py`), your devices and who is the master (`devices.py`, `master.py`) | domain, llm |
| `memory/` | Reading `profile.md`, what you wrote apart from what was learned, and the same as your devices share it (`shared.py`) | config |
| `agent/` | The loop, what may go on in the background (`background.py`), prompts, instant commands, code mode (`code.py`, `code_run.py`, `signatures.py`), the tools Groot makes for itself (`made.py`) and who writes them (`writer.py`), how things are done for the user (`skills.py`), long tasks (`plan.py`), what follows a private write (`follow.py`), whether the user's own words asked for a change (`asked.py`), what may run without a click (`approvals.py`), files sent with a question as the model is given them (`files.py`), mail triage | domain, llm, tools, storage |
| `core/` | Events, `handle(event)`, answers of work in the background until a client has told them (`finished.py`), the whiteboard and its live cards (`board.py`), jobs, the scheduler, action confirmation, evals, the `groot perf` report, your devices (`group.py` holds its parts together, see [below](#your-devices-end-to-end)), what is due (`deadlines.py`), what quiet hours hold back (`quiet.py`), what is kept about you and deleting it (`privacy.py`), the workspaces and adding files to them (`workspaces.py`), listing and cancelling reminders (`reminders.py`), scheduled tasks as you see them (`schedules.py`) and doing them (`jobs/scheduled.py`), your rules for what needs no click (`approvals.py`), opening files sent with a question (`attachments.py`), what a new conversation is told of earlier ones (`recap.py`), the chat in an app such as Discord (`chat.py`), the conversation timeline's wording (`timeline.py`) | agent and everything below it |
| `integrations/` | Vendor clients: Google OAuth, Calendar MCP, Gmail MCP, the sign-in for Drive, Docs and Sheets (`google/files.py`); the connection to Discord (`discord/bot.py`) and between your devices (`iroh/line.py`); the app Groot runs in on a phone (`android.py`) | config, domain, errors, callback, tools.connect, tools.registry |
| `servers/` | First-party MCP servers (`rules`, `memory`, `recall`, `reminders`, `schedules`, `todos`, `tasks`, `skills`, `toolbox`, `pages`, `workspace`, `whiteboard`, `computer`, `desk`), each runnable as `python -m`, and all inside the service where no program can be started (`in_process.py`) | domain, integrations, llm.agent_cli, memory, storage.journal, tools.registry |
| `voice/` | Shared microphone, local Voice ID, wake detection, endpointing, transcription, speech engines, steering a running task, client commands, starting again when a setting changed on another device (`follow.py`) | client, config, domain, errors |
| `callback.py` | The browser's answer to a sign-in, and calling one off | errors |
| `client.py` | Authenticated service requests for CLI and voice | api.auth, config, domain, errors |
| `notify/` | Jobs deliver to each selected banner and to a connected Discord, each with one fixed destination | config, errors, domain, integrations.discord.account (whose bot it is), integrations.android (the app that shows them), voice (the engines that read a reminder aloud) |
| `settings_catalog.py`, `envfile.py`, `shared_settings.py` | Settings schema and validated atomic edits for CLI and Mac, and which settings your devices share | config, registries, errors, storage.files |
| `bootstrap.py` | Wiring everything together: the only composition root | everything above |
| `api/` | HTTP routes and bearer auth | core, bootstrap |
| `service.py` | One run of the service, for `groot serve` and for the app on a phone | api, bootstrap |
| `cli.py` | The `groot` command | anything |

Dependencies point down this table and never form a cycle. Vendor SDKs are
imported only in `llm/<vendor>.py` and `integrations/<vendor>/`, and the agent
loop never imports a server or an integration.

## A question, end to end

1. Typed questions use `groot ask`. Voice hotkeys reach `groot voice --stdio` over a private pipe. Both use `client.py`, which POSTs `{"text": ...}` to `/events` with the bearer token.
2. `handle(event)` stamps the current time in your zone. If the last answer came less than `GROOT_CONVERSATION_MINUTES` ago, or the question comes from a conversation session (`in_session`, the helper's ⌥⇧/), it takes that conversation from `core/conversations.py` (in memory only) to follow up on; otherwise it loads `profile.md`, the loop starts a new one and `core/recap.py` adds what the journal holds that this question needs.
3. A new conversation opens a model session with a cacheable system prompt and a sorted tool list. Smart context gives a clear calendar or workspace question a smaller set (`agent/routing.py`) with the learned facts for that set (`core/context.py`, the same for every question, so the prompt cache holds); anything that can be about the Mac gets every tool, so a Mac conversation stays in one session. The loop sends the question with the date, time, zone and whether a field can be filled. Related follow-ups share that session, and its set only ever widens. When the model asks for more tools, at any point, or at the token budget, a compact session keeps the last three redacted exchanges and the same permission state.
4. For each tool call the loop asks `domain/permissions.decide`: reads run, writes others can see become **proposals**, and one of those runs at once when the user's own words ordered it or a rule of theirs allows it ([approvals.md](approvals.md)).
   Files sent with the question are opened first by `core/attachments.py`, go to the model as text and pictures, and count as other people's text ([attachments.md](attachments.md)).
   Tools of servers you added are, past about ten, called from code instead: the model calls `run_code`, `agent/code.py` runs it in `tools/sandbox.py`, and each call the code makes comes back to the loop for the same decision ([code-mode.md](code-mode.md)).
   When no tool fits, the model may ask for one: `make_tool` has a script written by the model chosen for that (`agent/writer.py`), checks and tries it, saves it through the same decision, and `run_made_tool` runs it from then on ([made-tools.md](made-tools.md)).
   How something is done for the user is a skill, text in `servers/skills/`: the instructions list the titles (`agent/skills.py`), and the model reads one with a tool, or the loop does first when the question plainly names it. After an answer `core/jobs/skills.py` may work one out ([skills.md](skills.md)).
   A web page is read by `servers/pages/`. Once other people's text has been read, an address nobody named becomes a proposal, and after the user's yes `core/pages.py` brings the page into the conversation and the answer goes on ([web-pages.md](web-pages.md)).
5. The rules server queries its source (fixture or Google), maps results to narrow domain models (no descriptions, bodies or links), applies your rulebook and returns what passes.
6. An answer that finished is kept with its conversation for follow-ups; anything else drops it. The answer comes back as plain text, with any proposals listed in full. The request is logged with tools, tokens and latency, never the question or answer.

## Work in the background, end to end

1. Every run starts with a `Front` (`agent/background.py`): a client waits for its answer. The run
   leaves it when it makes a tool, when `GROOT_BACKGROUND_AFTER_SECONDS` have passed, when the user
   asks something else (`make_way`), or when they said "in the background". It stays if it has
   acted on the Mac, if `AT_ONCE` are already going, or if no client on that device asks for
   finished work: nobody could be told.
2. The client gets a reply at once, with the outcome `background`, and the lane is free. The run
   goes on in the same loop with the same checks, and with less: steps on the Mac and fills are
   refused from then on (`_may_go`).
3. The next question follows up on what was said before the run. How the run ended reaches it as a
   note, tainted if the run was; if nothing else was asked meanwhile, the run's own conversation
   carries on instead. With `background_work` the model can stop one, or pass on what the user
   just said, in their words only.
4. The answer waits in `core/finished.py`, in memory only. The voice runtime of the device that
   asked (a random id, `client.device_id`) keeps a `GET /finished` open, hands the answer to the
   helper, and says it when nobody is talking, if it was asked aloud.
5. When the service stops, so does the work. The task list remembers which, and the user is told.

Calls to one server can overlap, so Groot's own servers that keep something on disk take them
one at a time (`servers/local.py`): two changes at the same moment are both kept.

Scheduled jobs run side by side as well (`core/scheduler.py`): a slow briefing doesn't hold up a
reminder, and a job that is still running isn't started twice.

## A message on Discord, end to end

1. With a bot token set, the service opens the connection beside the scheduler
   (`talk_on_discord` in `bootstrap.py`): out to Discord, so nothing here listens to the
   network. If it fails for good it says why in the log, and the rest of Groot goes on.
2. `integrations/discord/bot.py`, the only code that imports `discord.py`, drops everything but
   direct messages from whoever made the bot, which Discord itself says. It keeps the id of
   the last one heard, before it is answered, and after a break asks for those written since.
3. `core/chat.py` knows no app. It turns the message into a `UserMessage` with `away` set and
   neither `can_control` nor `can_fill`, so steps on the Mac and fills are refused as for any
   other client. `about` carries the notification the user answers: a note for the model, and
   other people's text, so it taints the conversation.
4. A message that comes while another is answered makes it leave for the background
   (`make_way`); "stop" steers it. The chat is a device of its own for `core/finished.py`, which
   also keeps an answer that Discord wouldn't take until it does.
5. A proposal is sent in full, and the buttons only after all of it has arrived. A press by
   the owner goes to `core/actions.py`, which runs what was stored. The buttons carry only the
   action's id, so they work after a restart too.
6. No address leaves as a link (`integrations/discord/text.py`).

Notifications take a way of their own (`notify/discord.py`, one request each), so they arrive
while the connection is down.

## Your devices, end to end

Every device runs the whole service on its own full copy, and none of this is on the path of an
answer. `core/group.py` holds the parts together. With one device they exist and do nothing: no connection, no
triggers, no notes.

**Who they are** (`core/devices.py`)

1. It holds the rules and knows no network; `integrations/iroh/line.py`, the only
   code that imports `iroh`, holds the connection. `bootstrap.py` joins them, and loads iroh only
   when a line is opened.
2. A device's key (`device-key`) is its address. iroh proves which key is on the other side
   before a connection stands. `Answers.admit` then says whether it is heard, before
   anything is read and again for each question.
3. Adding: `invite` makes a secret that lives for ten minutes, in memory only. The newcomer knocks
   with it every two seconds until the user has said yes or no on the first device (`decide`).
4. Every ten seconds each device says hello to all the others at once: whom it knows and whom
   it knows to be removed (`storage/devices.py`), what it can do, who the master is and which conversation it has.
   A device that answered in the last 25 seconds counts as there. The other parts listen as `Follower`s and add
   their questions to `devices.answers`.
5. A removed key never counts again. A device left alone stays reachable until the ones it removed
   have heard so, for 30 days at most, and then closes the line.

**One set of data** (`core/sync.py`)

1. The stores know nothing of it. Triggers in SQLite (`storage/sync.py`) note which part of which row changed, in the
   transaction that changes it, with a time and the device. `storage/synced.py` says which tables.
2. Files (`profile.md`, `servers.toml`, `settings.env`, sign-ins…) are read into rows and written back
   (`storage/shared.py`, `core/shared_files.py`), so they travel the same way.
3. A device tells the others that there is something new; each asks for what came after the point it has read up to.
   Of two versions the later stays, everywhere, whatever arrives first. No device orders changes for the others.
   A deletion is noted and reaches all, but for what a device drops for its age (`by_age`). What belonged to something deleted goes too
   (`_mend`), and only once that deletion has been heard of: until then the rest may still be on its way.
4. What the service read at its start and has changed since makes it start again once it has nothing to do, and never while a device is joining or a code for one is out (`core/restarts.py`).

**What must happen once** (`core/master.py`)

1. The master is one of the devices, for the time being. The highest term is right. The scheduler, the Discord connection and
   renewing sign-ins (`core/signins.py`) ask `leads()` or `may_renew()`.
2. After a sleep, or when its clock was set, a device does none of it until it has asked the others.
3. A sign-in the user has just renewed by hand is known to be the newest (`MasterState.fresh`), whatever else a device missed.
4. What devices tell each other is in UTC.

**The same assistant**

1. `core/talks.py` hands the conversation to the others after each answer: the transcript, and the `RunState` with its
   taint. It is in memory only, there too.
2. `core/telling.py` sends what is due to the device used last (`core/presence.py`); `core/nearest.py` settles which one answers "Hey Groot".
3. A proposal belongs to the device that made it, which runs it once, wherever the yes was given (`core/actions.py`).

**Work for another device** (`core/work.py`)

1. Only the hub knows where a tool runs. A server that doesn't work here lists its tools as another device described them
   (`tools/known.py`), and `ToolHub.call` passes the call to `Elsewhere`. The loop sees no difference, so every check in `_execute` holds.
2. The device that does it checks again: a server the user added, the same level in its own registry and, for a change, the
   proposal the user confirmed, claimed once for good. A proposal runs only on the device that made it, as it was made
   there (`proposed_here`): one that came from elsewhere, or was changed there, is offered as a new card.
3. Agent runs that no device can do now wait in the notebook, and the device they were proposed on gives each out once.

The store of devices belongs to the event loop: read `Devices.others()` and the like there, never in a thread.

## The whiteboard, end to end

1. The model calls `whiteboard__show`, a `private_write`. The server turns the card's text into
   typed blocks (`domain/board/`), or refuses it with the line that can't be drawn, and keeps it.
2. The loop asks its `Follow` what came of it. `core/board.py` answers: for a live card it reads
   the tool the card names through `AgentLoop.read_live` (a made tool, or one that is `read` right
   now), draws what came back and tells the model only what kind of thing it is. If that can't be
   drawn the card is taken back and the call fails. What was read taints the run as usual.
3. The helper's `groot board --watch` keeps a `GET /board?after=<revision>` open, gets the cards
   and draws them (`Board*.swift`). If nobody is watching, the model is told to answer in words too.
4. `ToolHub.on_change` tells the board of every change that succeeded, whoever made it. Live
   cards that ask the same server are read again at once; the others when somebody looks.

The Today, Notebook, Tools and Activity beside the cards are the user's own reads and clicks, each
through the `groot` command and route a terminal uses. `core/reminders.py` is the one for
reminders. A notebook document and a tool's output are drawn from the same blocks as a card. See
[board.md](board.md).

## Screen and fill, end to end

1. Holding ⌥⇧S makes the helper note the focused field and capture the front
   window: its text through Accessibility (password fields skipped) and a
   screenshot through ScreenCaptureKit, into a file only the user can read.
2. It runs `groot ask --screen <file> --fill --json`. The CLI reads the file,
   deletes it and posts `screen` and `can_fill` with the question.
3. The loop starts the run tainted (`RunState(read_untrusted=True)`): a change to
   memory or to-dos runs only if the user asked for it. The screenshot
   goes to the model as an image and the text in an escaped `<screen>` block.
4. A `local_input` tool (`desk__fill_field`) runs without asking, only when
   `can_fill` is set. Its cleaned text comes back in `EventResult.client_actions`.
5. The CLI prints the result as one line before speaking; the helper types the
   fill into the noted field, at the cursor, without pressing any key. It
   refuses terminals and password fields (`FillRules` in the helper).

## A task on the Mac, end to end

1. The helper sends every question with `--control` (`can_control`), and from
   then until the answer arrives its control endpoint (`Control.swift`, loopback
   only, token in `helper.json`) accepts steps.
2. The model calls `computer__open_url`, `computer__click`, `computer__drag` and the rest. They
   are `local_control`: the loop runs them without asking, but only when the
   event says `can_control`, and once one has run the run may take up to
   `GROOT_CONTROL_MAX_STEPS` rounds instead of `GROOT_MAX_TOOL_ROUNDS`; a long task
   the model has planned gets `GROOT_PLANNED_MAX_STEPS` (`agent/plan.py`).
3. `servers/computer` passes each step to the helper. `ControlRules` refuses
   off-limits apps and password fields, or asks the user (**Do it** / **Stop** in the Groot panel, clicked or said: `Confirm.swift`)
   before a Send/Buy/Delete-style click or a Return in a messaging app. Then the
   helper brings the task's app to the front through Accessibility (macOS
   drops clicks on an app that isn't), finds the window the last screenshot
   showed at that point wherever it has moved, and sends input directly to
   that window. `ControlInput.swift` builds the events, setting the point
   within the window that AppKit reads (`WindowLocation`), and draws a
   click-through pointer. It then waits until the display has changed and
   held still, or not changed at all (`ControlScreen.swift`), and replies with
   a screenshot of the display the app is on (or the one the model asked to
   see), excluding both pointers, Groot's own windows and off-limits apps.
4. The screenshot goes back to the model in the tool result. It is other
   people's text, so the run is tainted (`untrusted_content`). The transcript
   only grows between requests, so each step reads the one before it from the
   prompt cache; editing an earlier message would re-write the whole
   conversation into the cache (and, on Claude, invalidate every later
   thinking block). Old screenshots therefore go in batches: once
   `SCREENSHOT_LIMIT` (12) are in the transcript, all but the latest
   `SCREENSHOTS_KEPT` (3) are dropped at once. The OpenAI-compatible adapter
   (OCP) and the ChatGPT-plan adapter do this themselves; the Anthropic adapter never edits its transcript
   and has the API clear old Mac steps (`context_management`, only tools the
   hub marks `mac_step`); the OpenAI Responses transcript is held by OpenAI,
   so it keeps them all.
5. Esc stops the helper's `groot ask` and makes the endpoint refuse every
   further step, so the run ends at its next step whatever the model wants.

While a task runs, the user can steer it. `handle(event)` sorts what was said
(`domain/intent.py`) and, for a message marked `steer` or a plain stop,
pause, resume, correction or "then …", hands it to the run's `Steering`
(`agent/steering.py`) and answers at once. The loop looks at it only at safe
points: before each model call; during one, where a stop or a correction
cancels the request (nothing was added to the transcript yet, so it stays
valid); and before each tool call, where a step planned before a pause or
correction is not run and the model is told to look again. A step already
sent to the helper always finishes; afterwards the loop calls
`computer__release_all` through `_execute`, so nothing stays held. Tasks on
the Mac take turns through one lane, which a run in the background has left; "then …" runs in the same conversation
once the task is done. Every request is a task on the board (`core/tasks.py`),
kept by the `tasks` server's internal tools.

Several independent read tools in one model turn run together. Each helper
reply carries its own timings (acting, waiting for the screen, the
screenshot); the computer server passes them in the result's structured part,
which the hub reads and the model never sees, and the loop splits them out of
the step's tool stage.

A step's result can also carry the task's closing line (`finished`, from the
step's `done`). The computer server passes it on only when the step visibly
worked, the hub only from Groot's own servers, and the loop ends the run on it
only when it came with the turn's last call, nothing failed and the user is
not steering, waiting to confirm something or asking to be told something.

When the user starts speaking, the voice runtime calls
`/conversation/prepare`, which carries no words. `EventHandler.prepare`
prepares the current conversation below budget, or a new one with every tool,
which then serves the first question whatever its scope.
`LLMSession.prepare` lets the adapter get ready. Only the ChatGPT adapter
does something with it, over the connection each of its conversations keeps
open (`llm/chatgpt_connection.py`).

An instant command ("scroll down", "click Reply", `agent/instant.py`) skips step
2: `handle(event)` matches the whole question against a fixed list of
phrases, and `AgentLoop.run_instant` sends its steps through the same
`_execute` as the model's calls (registry level, `can_control`, `decide`),
without opening a model session. When the helper did nothing because it
couldn't tell what was meant (`UNCLEAR` in `domain/screen.py`), the question
goes to the model; a refusal, a "no" or Esc never does. "Go back" and the other browser keys first
take a screenshot step to check that a browser is in front, and otherwise
hand the question to the model.

## A timer, end to end

`core/scheduler.py` fires `TimerEvent`s into the same `handle(event)`. Jobs
gather data in code through internal read tools (`rules__mail_scan`), triage
mail with the same `agent/triage.py` that `groot eval-mail` measures, and give the
model **no tools at all** when writing a briefing. Code then sends the text,
stripped of links, to you on each channel you selected. Mail alerts involve no
model: sender and subject, when an `alert` rule fires.

A [scheduled task](scheduled-tasks.md) is the one job with tools, since the user asked for it in
words. `core/jobs/scheduled.py` takes what is due from the schedules server and fires each as a
`ScheduledTask` event of its own. `handle` runs it in a new conversation that is in the background from
the start, so it has every check and no Mac. It isn't awaited: no job waits for another.

## A write, end to end

The [workspace server](workspace.md) owns the notebook and its background
workers. A report and its completed run state commit together. The registry
marks every result untrusted. Edits are local, revisioned private writes.
Starting and cancelling workers need the user's word or a click. The action executor
atomically claims the proposal before calling MCP so concurrent confirmations
cannot launch the same run twice.

The model calls `rules__create_hold`. The registry says `reversible_write`, so
the loop makes a `PendingAction` with the exact arguments. If a rule of the user's
covers it (`domain/approvals.py`), or `agent/asked.py` (`ordered`) finds that their own
words ordered exactly this, it runs at once through `core/actions.py` (`carry_out`) and the
model gets the result. Otherwise it is stored and the model is told that
it has not run. You see it in full (`groot actions`) and run `groot confirm
<id>`. Either way `core/actions.py` re-checks that the tool and its permission level are
unchanged, and then runs exactly what was stored. A proposal made after reading
other people's text says so wherever it is shown. Proposals expire after 30
minutes.

Changes to memory and to-dos run without asking, as long as they are the user's.
Until a conversation has read other people's text, everything in it is. After
that, `agent/loop.py` checks each one: a fact that only repeats the user's own
words passes in code (`in_own_words`), and for anything else `agent/asked.py` puts
two questions to the model, apart from the conversation: did the user ask for
this, and does everything it writes come from them? It sees only the user's
words, the profile and the change, so nothing a stranger wrote can answer.
Two yeses run it. Anything else becomes a proposal, never a refusal. If the
check can't be made, a fact to remember is left for the learning job and
anything else is proposed.

A write that runs without asking (`private_write`, `local_input`) goes into the
write log (`storage/writes.py`) as its tool, time and the id of what it changed,
never its text. `core/history.py` joins those ids with the reminders, to-dos and
facts listed right now, plus the proposals that ran and why each could, for `groot history`.

## How to grow it

**A new capability** (notes, home devices, any other system):
write an MCP server, in `servers/<name>/` if it's yours, then register it:

```toml
[servers.notes]
module = "groot.servers.notes"     # or command = "...", or url = "https://..."
permission = "read"
tool_permissions = { add_note = "reversible_write" }  # runs when ordered, else a proposal
untrusted_content = false          # true if results carry text others wrote
asked_only = false                 # true to run it after untrusted content only if the user asked
always_same = {}                   # by tool, what a rule that always allows it must name
internal_tools = []                # tools for Groot's jobs, hidden from the model
```

The loop doesn't change.

**A new trigger** (phone message, webhook): add a model to `core/events.py`,
add it to the `Event` union, and add a branch in `EventHandler.handle`.

**A new job**: implement `Job.run(now)` in `core/jobs/`, add its name to
`JobName`, wire it in `bootstrap.py` and give it a `Schedule`.

**A new model provider**: implement `BaseLLMProvider` and `LLMSession` in
`llm/<vendor>.py` and add one line to `llm/registry.py`. Say with `ModelUnavailable` when another model could
answer instead, and take over what one said in `adopt`: then it can be a backup, and have some.

**A new notification channel**: subclass `Notifier` in `notify/` and add it to
`notify/registry.py` and `NOTIFY_CHANNELS` in `config.py`. Each channel must send
to one fixed recipient.

**A new chat app**: an adapter in `integrations/<app>/` with `core/chat.py`'s `Room` (say,
offer) that passes on what one person writes and presses, started in `bootstrap.py`. Its
settings go in the `Chat Apps` group, beside Discord's, and its test in `ChatApp.all`
(`clients/macos/Sources/Settings.swift`).

**A new rule**: mail rules are data in `~/.groot/rulebook.toml` (check with
`groot rules-check`). Calendar rules are code in
`servers/rules/rulebook/calendar.py`, with a test.

**A new table**: append a migration to `MIGRATIONS` in `storage/database.py`.
Never edit one that has shipped.

## Security model in code

| Control | Where |
| --- | --- |
| Loopback only, bearer token | `config.py` (`_loopback_only`), `api/auth.py` |
| Between devices, only keys the user said yes to, checked before anything is read and for each question | `core/devices.py` (`admit`), `integrations/iroh/line.py` |
| No device can ask as the user, say yes for them or reach another's Mac: what they may ask of each other is a short list of questions | `devices.answers`, `core/work.py` (`_answer_call`) |
| A change handed to another device runs only as the proposal the user confirmed, and once | `core/work.py` (`_confirmed`), `storage/actions.py` (`claim`) |
| A sign-in is renewed by one device only, which knows it has the newest | `core/master.py` (`may_renew`), `core/signins.py` |
| Nothing another device says erases what is on this one: a removed device keeps all but the sign-ins only one may renew; a lost one's sign-ins are ended | `core/sync.py` (`removed`), `core/lost.py`, `tests/test_data_safety.py` |
| A device joins whole or not at all, with a copy put aside on both sides first | `core/sync.py` (`join`), `core/backups.py` |
| Permission levels enforced before every call | `domain/permissions.py`, `agent/loop.py` |
| Writes become proposals; confirmed actions run exactly as stored | `storage/actions.py`, `core/actions.py` |
| A change runs without a click only if it can be undone and the user's own words ordered it, or a rule of theirs covers it; after other people's text a rule needs their words too | `domain/permissions.py` (`decide`), `agent/asked.py` (`ordered`), `agent/loop.py` |
| Only the user makes such a rule; one for email names who it goes to, and it does nothing while the tool has another level | `core/approvals.py`, `always_same` in the registry, `domain/approvals.py` (`Rule.covers`) |
| Words an open microphone heard never stand for a yes with Voice ID on | `RunState.unsure`, `clients/macos/Sources/Consent.swift` |
| A scheduled task is taken before it runs, so none is done twice, and never touches the Mac | `servers/schedules/server.py` (`begin_task`), `core/handler.py` (`_on_schedule`) |
| Files sent with a question are in memory only, and taint the conversation | `core/attachments.py`, `agent/files.py`, `agent/loop.py` |
| A change to an event runs only on the event the proposal showed | `servers/rules/shown.py` |
| An earlier answer that may repeat other people's text taints the conversation it comes back into | `core/recap.py`, `core/handler.py` (`_look_back`) |
| Learning is given only the user's words, and has no tools | `core/jobs/learn.py` |
| After untrusted content, memory and to-dos change only if the user asked, else they are proposed | `RunState.read_untrusted`, `asked_only` in the registry, `agent/asked.py` |
| A fact in the user's own words needs no such check | `in_own_words` in `domain/intent.py`, `RunState.said`, `agent/loop.py` |
| Only a plain yes does a step on the Mac; other replies come back as the user's words | `clients/macos/Sources/SpokenAnswer.swift`, `HelperReply.said`, `agent/loop.py` |
| A yes covers one step of its kind, in its window, until anything changes or the user says anything else; a yes to all like it, the rest of that kind there, never paying | `clients/macos/Sources/Consent.swift` |
| A run carrying the screen starts tainted; screen text cannot close its block | `agent/loop.py`, `agent/prompt.py` (`build_user_turn`) |
| Fills offered only to clients that can type, one per answer, never submitted | `local_input` in `domain/permissions.py`, `agent/loop.py`, `clients/macos/Sources/Fill.swift` |
| Steps on the Mac only from the helper, only while it answers, stopped by Esc, instant commands included | `local_control`, `can_control` in `agent/loop.py` (`_execute`, `run_instant`); `Controller` in `clients/macos/Sources/Control.swift` |
| Off-limits apps, password fields, and a yes before sending, buying or deleting that wasn't ordered, in code | `clients/macos/Sources/ControlRules.swift` (checked by `Groot --self-test`) |
| The control endpoint is loopback only, with a per-launch token only the user can read | `ControlServer` in `Control.swift`, `servers/computer/helper.py` |
| No raw fields reach the model | `domain/calendar.py`, `domain/mail.py` (`for_model`, `heading`), `domain/mail_text.py`, `domain/text.py` |
| Safety rules drop OTPs and resets before your rules run; a code anywhere else is hidden | `servers/rules/rulebook/mail.py` (`SENSITIVE_SUBJECT`), `domain/mail_text.py` (`hide_codes`) |
| A message is opened whole only if the rulebook lets it through | `servers/rules/read_tools.py` (`allowed`) |
| Read-only Google scopes; `calendar.events` only with holds or event changes on, `gmail.send` only with sending on | `integrations/google/oauth.py` (`required_scopes`) |
| Events change only on your calendars; email only to plain addresses | `servers/rules/event_tools.py`, `servers/rules/send_tools.py` |
| Discord is heard only in the private chat with whoever made the bot, presses of buttons included | `integrations/discord/bot.py` (`is_owner`) |
| Nothing sent to Discord holds a link it could fetch | `integrations/discord/text.py`, `notify/base.py` (`strip_links`) |
| Holds touch only events Groot created | `integrations/google/calendar.py` (`HOLD_MARKER` checked before delete) |
| Google token held only by the rules server | the rules server runs as a child process |
| Groot's own child servers get only `GROOT_*` env vars; servers you add get only their own env, a time limit, and are skipped if they fail | `tools/hub.py` (`client_target`, `_connect_added`) |
| Servers you add: only read, reversible or irreversible levels; unmarked tools ask first; always untrusted; secrets never listed | `tools/registry.py` (`_check_added`), `tools/manage.py` (`listing`) |
| Code the model writes calls tools only through the loop's own checks, never a step on the Mac or a fill | `agent/loop.py` (`_from_code`, `_execute`), `agent/code.py`, `agent/code_run.py` |
| A skill gives no power, and one worked out after other people's text does nothing until you keep it | `servers/skills/server.py` (`learn`, `keep_draft`), `core/jobs/skills.py` (`Done.tainted`), `config/servers.toml` (`confirm_after_untrusted`) |
| After other people's text, an address is opened unasked only if somebody else named it letter for letter, so nothing Groot read can leave inside one | `addresses` in the registry, `domain/addresses.py`, `domain/permissions.py` (`decide`) |
| Groot's own code reaches the web in one way only: https, public addresses, no credentials, each redirect checked | `servers/outbound.py` |
| A made tool reaches only the websites and folders you approved for it, checked on every call; reading only | `servers/toolbox/gate.py`, `servers/toolbox/server.py` (`reaching`) |
| A made tool with access is kept only after your yes, and runs exactly as shown; on a timer nothing is changed | `config/servers.toml` (`toolbox`), `agent/loop.py` (`_make_tool`, `_from_code`), `core/toolbox.py` |
| A live card only reads, checked each time; what it showed is never kept | `agent/loop.py` (`read_live`), `core/board.py` |
| A card can't run, load or open anything by itself | `domain/board/blocks.py`, `clients/macos/Sources/BoardBlocks.swift` (`inline`), `BoardView.swift` |
| That code has no files, network, environment or processes: an interpreter without them, in a fresh process, jailed by macOS; if it can't start, there is no code mode | `tools/sandbox.py`, `bootstrap.py` (`open_sandbox`) |
| The ChatGPT plan's tokens are read by the model adapter alone, never from the environment, and copied only to the user's own devices | `llm/chatgpt_auth.py` (`ChatGPTTokens`), owner-only `chatgpt-auth.json` |
| Nothing first-party is sent unasked (`send_email` is `irreversible_write`); tools from servers you add run unasked only if you marked them read; briefings written without tools | `core/jobs/briefing.py`, `notify/`, `tools/registry.py` |
| No questions, answers or bodies in logs; mail-derived rows purged | `storage/database.py`, `core/jobs/purge.py` |
| History keeps kinds and ids, never text, so forgetting really forgets | `storage/writes.py` (`ref_of`), `core/history.py` |

## Not built, on purpose

- **Mail drafts, and mail from your own address.** They need access to your real account, which stays undecided (default: no). Email is sent from the assistant account.
- **Device control.** Later, as a separate server marked `physical`.
- **Reconnecting a crashed MCP server.** Restart the service.


## Local speaker verification

`voice/speaker/` loads only on a client that enables Voice ID or manages its
voiceprint. The runtime starts one speculative check per pause on one worker.
Only a completed utterance can update the 30-second match window. The service
can prepare early without words. Only accepted requests reach the usual event
path. A task stop or pause uses a fixed command, and a card reply goes only to
the Mac guard, which may take a refusal from anyone. The helper requires a click
to approve cards while Voice ID is on.

A local CLI connection borrows the microphone during enrollment. Closing the
connection reloads the switch and profile before listening resumes. The model
is pinned by digest. An unavailable or changed file blocks open-mic requests.
The model file and switch stay local. The profile identifies inputs by device ID,
input name and mode, and is shared like any other file (`voice/speaker/file.py`,
`core/shared_files.py`): a row for each input, so two devices can each learn one at
once. An input whose voice doesn't fit the one known longest is kept apart, never
averaged in. A running check takes up a profile that changed (`Verifier.validate`),
and blocks when it is gone.

Between devices, `core/nearest.py` hears from the runtime only `recognized` or
`refused` (`POST /voice/heard`). A device that heard the question less loudly, and
recognized the voice, waits for the verdict of the nearer ones and answers when all refused.
