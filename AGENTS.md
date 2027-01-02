# Agent Guidelines

## Project Overview

Groot is a single-user personal assistant. A hotkey sends a question to a local
service, which answers from the user's calendar (later mail, notes, devices)
through rules the user owns. Features: `docs/features.md`; guides: `docs/`.

Python 3.13, uv, FastAPI, the MCP Python SDK (2.x), the Anthropic SDK.

---

## Core Principles

### Every Capability Is An MCP Server

The agent loop (`agent/loop.py`) speaks only MCP, through `tools/hub.py`, and
there is one way in: an entry in the registry (`tools/registry.py`). Groot's
own servers are entries in `config/servers.toml`, with their code in
`servers/<name>/`. Anything else (Jira, Slack, GitHub, a future Outlook) is an
existing MCP server the user adds in Settings → MCP Servers or `groot mcp`,
stored in `~/.groot/servers.toml` with the same schema: never new code, a
per-service setting or an edit to the loop. Ready-made ones are data in
`config/mcp_presets.toml`. Write a first-party server only for what must stay
under Groot's own rules (the rules layer, the Mac helper's tools, Groot's own data).
Google Calendar and Gmail are registry entries too (`google_calendar`, `gmail`),
marked `behind = "rules"`: the hub never connects to them and the model never
sees their tools; only the rules server does, through the same connection
code (`tools/connect.py`). They are listed, signed in to and turned on or off
on the same page.

### Permission Levels Belong To The Registry

A tool's level (`read`, `private_write`, `local_input`, `local_control`, `reversible_write`, `irreversible_write`, `physical`)
is set in the registry, never by the server or its annotations. The loop
enforces it through `domain/permissions.py`. Never add a path that runs a tool
without that check. `always_same` there names the arguments a rule of the user's must fix
(`send_email`: who it goes to). A server the user adds can only be `read`,
`reversible_write` or `irreversible_write`; a tool they have not marked starts
as `irreversible_write`, and its results always count as untrusted. A server's
`readOnlyHint` is shown to the user when they choose, never used as a level.

### Code Mode Adds A Way, Never A Power

Once the servers the user added have many tools, the model calls them from
Python it writes with `run_code` (`agent/code.py`), instead of having every
definition listed. Every call from code goes through `_execute` in the loop like
a direct one: never give code a function that skips it. `local_control`,
`local_input` and `internal_tools` are never callable from code. The code runs
only in `tools/sandbox.py`, the one module that imports Monty: no files,
network, environment or processes. When the sandbox can't start, the tools are
listed as before; never fall back to a weaker one. Groot's own tools, the Mac's
above all, stay listed directly. Before changing what is listed or the
instructions for code, run `benchmarks/live_model.py`: Mac tasks must not get
slower (`docs/code-mode.md`).

### Made Tools Are Data, Run In The Sandbox

When Groot is missing something, the model asks for a small script with `make_tool`
and runs it later with `run_made_tool` (`agent/made.py`, `docs/made-tools.md`). The
script is written by the model chosen for that (`tool_writer`, `agent/writer.py`), asked
with no tools and given only the task, never the conversation: what it returns is
checked like anything a model writes. When a trial has read other people's text, the
next writing counts as made after it. The toolbox server (`servers/toolbox/`) keeps a
tool; it never runs one. A script gets only the Groot tools named in its `uses`, each call through `_execute`, and for approved
websites and folders the gate's `fetch`, `list_files` and `read_file`
(`servers/toolbox/gate.py`): internal tools, called only by the runner, which adds
the tool's id outside the script; the server checks what is approved on every call.
The gate only reads: never add a method but GET, a header of the user's, a write or
a sign-in to it. A tool with a website or folder is saved only by
`save_tool_with_access`, always a proposal; `save_tool` must keep refusing one.
The server is `confirm_after_untrusted`: after other people's text every change is a
proposal. Turning on, going back and restoring are the user's clicks, so internal.
On a timer (`core/jobs/made_tools.py`) nobody can say yes: only `read` calls run.
What needs judging or doing at a time is a scheduled task instead (below).
Prefer teaching Groot nothing new in code when a made tool could do it.

### Skills Are Text, Never Power

How something is done for the user is a skill (`servers/skills/`, `agent/skills.py`, `docs/skills.md`):
a title, when it applies and the steps, as text the model reads. It is never run and names no
permission: each step it describes goes through `_execute` like any other. The instructions hold
only titles, the same in every conversation until one changes. What Groot works out by itself
(`core/jobs/skills.py`) comes from a request with no tools, after the user has gone quiet, and is kept
in memory only until then. It is a draft whenever other people's text was read on the way, or when it would
change what the user wrote: a draft is never given to the model, and only the user's click keeps one.
Keeping, turning on, going back and restoring are therefore internal. Each device looks at what was done on it.

### A Web Address Can Carry Something Out

Groot reads web pages with `read_page` (`servers/pages/`, `docs/web-pages.md`), which only reads. What it has
read could leave inside an address, so once a conversation is tainted it opens by itself only one that somebody
else named, letter for letter (`domain/addresses.py`): the user, their screen, a page or a search result.
Any other is a proposal, never a refusal, and the user's yes brings the page into the conversation
(`core/pages.py`). A tool of Groot's own that opens an address says so in the registry (`addresses`) and gets this
from `decide`; never check it in a server, and never let what the model wrote, mail, code's output or Groot's own
notes name one. Made tools and live cards can't use it at all: nobody is there to say yes.
Anything of Groot's own that reaches the web goes through `servers/outbound.py`: never a second client.
A website that needs reading in its own way is a `Site` in `servers/pages/sites/`, never a branch in the reader.

### The Board Shows, It Never Acts

Groot's whiteboard (`servers/whiteboard/`, `core/board.py`, `docs/board.md`) holds typed blocks
(`domain/board/`), written as short text to stay cheap: never HTML, a script, a picture from the
web or a link that opens by itself. A live card keeps a tool's name and arguments, never what came
back; the service reads it through `AgentLoop.read_live`, which takes only a tool that is `read`
at that moment or a made tool, on a timer's terms. The model is told what kind of thing a card
shows, never the data. What follows a private write in the loop goes through `Follow`
(`agent/follow.py`) and a change on a server through `ToolHub.on_change`: neither knows what the
board does with it. Keeping, removing and restoring one card are the user's clicks, so internal.
Beside the cards are places for what the user looks at (to-dos, memory, workspaces, made tools,
activity); Settings is for what they set, and nothing is in both. What they click there goes
through the `groot` command a terminal has, and no card can click it. Every word in the tools'
definitions is paid for in each new conversation: measure before adding one.

### The Rules Layer Is The Only Route To Personal Data

The model never calls Google's tools. It calls the rules server, which queries
the source (the registry entries behind it), applies `servers/rules/rulebook/` (calendar rules in code, mail
rules from the user's `rulebook.toml`) and returns only what passes. Tools for
Groot's own jobs are listed as `internal_tools` and never offered to the model.
Data models in `domain/` carry only fields the model may see: no descriptions or links.
Mail is listed without its text. Only `read_mail` (`servers/rules/read_tools.py`) opens a message,
its conversation or a file that came with it: one at a time, only what the rulebook lets through, and
only after `domain/mail_text.py` has taken out links, codes to sign in with and what its sender hid. Never
give a body or a file on another way. A job gets lists only.

### Plugin-Based LLM Layer

The loop depends on `llm/base.py` and never imports a vendor SDK. Vendor code
lives only in its adapter (`llm/anthropic.py`, `llm/openai.py`, `llm/chatgpt.py` with
its sign-in in `llm/chatgpt_auth.py` and open connection in
`llm/chatgpt_connection.py`, `llm/openai_compatible.py` for OCP and other Chat
Completions servers, `llm/agent_cli.py` for Claude Code and Codex, the only code that
starts them). A new provider is a new adapter plus one line in `llm/registry.py`.
Using the same provider with other settings goes through `with_settings`, never a second
instance: two could renew one sign-in at once and end it. Adapters keep the
vendor-format transcript inside their `LLMSession` and replay assistant turns unchanged.
Which model answers when the chosen one can't is decided in one place, `llm/backup.py`, for every provider alike: the loop, a job or an
adapter never picks another itself. An adapter only says that it can't answer (`ModelUnavailable`, never for a request that is wrong
or a model that declines) and takes over what another one said (`adopt`). A backup goes on where the task is, with the same checks
and the same `RunState`: no step is ever done again because the model changed.

### Every Trigger Is An Event

Clients and triggers enter through `EventHandler.handle(event)`: user messages
and the scheduler's `TimerEvent`s alike. Clients (`cli.py`, `clients/`) hold no
logic. What the user asked Groot to do later (`servers/schedules/`, `core/jobs/scheduled.py`,
`docs/scheduled-tasks.md`) is an event of its own, `ScheduledTask`: a new conversation, in the
background from the start, where only the words it was scheduled with are the user's. It is the only job
whose model has tools. It is moved to its next time before it starts, and tried again only if nothing
was changed: never do one twice. It can't schedule another, and nobody is there to answer it. A change it makes
unasked waits as a card for a day, and so does any of a task that only an open microphone heard with Voice ID on (`vouch_for_task`). Voice (`voice/`) only turns speech into a question and an answer into
speech, on the user's Mac; the question then travels like a typed one. The
helper's screen capture and fill only move text: what to say and type is
decided by the service.

### Voice ID Stays On The Client

With Voice ID on, only a recognized voice may ask or change anything in
conversation mode. An open microphone never gives consent, including on a
card that followed a held or typed question, and what it heard never counts as an order
(`asks_only`, `RunState.unsure`): a change it asks for is a card. Anybody may stop. Fail closed
when the model or voiceprint is unavailable. Never forward rejected speech
to the service, the timeline or a log. The Mac alone classifies card refusals.
Keep only numeric embeddings and input metadata in one owner-only file,
never recordings. Only the sync code sends that file, and only to the user's own
devices; the switch and the model stay on each. Between devices goes nothing
else but whether a voice was recognized, yes or no. No model sees the voiceprint or scores. Learning, removing
and forgetting are user actions, never tools.

### A Chat App Is A Client Without The Mac

On Discord the user's own bot is one more way to type (`docs/discord.md`). `core/chat.py` knows no
app; `integrations/discord/bot.py` is the only code that imports `discord.py`. It hears one
person, whoever made the bot, in their private chat, and checks that for every message, command
and button; anybody else gets no answer. Never set `can_control` or `can_fill` there: the user
isn't in front of the Mac to watch. A proposal is shown whole before its buttons, and a press runs
it through `core/actions.py`: never add a yes there that covers more than one. Files sent there are
read as with any question (`core/attachments.py`). What Groot sends holds no
link, since a chat app may fetch one by itself: answers go through `without_links`, details through
`exactly`. A notification the user answers comes back as `about`: other people's text.

### The User Never Waits For Groot

Anything that can take long goes on in the background, and the user is told once it is
done. There is one mechanism for it, never one per feature: a run leaves its `Front`
(`agent/background.py`), and its answer reaches the client through `core/finished.py`.
It leaves by itself after `background_after_seconds`; code that knows it will be long
(as `_make_tool` does) calls `front.leave`. A run may leave only when a client is there to
tell, and never after it has acted on the Mac. In the background it has the same checks
and fewer powers: `_may_go` refuses the Mac and fills, so never give it another way to
them. What the user says to it passes on in their own words only. Something new they say
makes way (`make_way`); only their stop ends it. Nothing in `handle` or in a client may
hold up the next question, and no scheduled job another. So calls to a server overlap: one
of Groot's own that keeps something on disk is a `LocalServer` (`servers/local.py`), whose
plain functions take turns. Make a tool `async` only when it waits for something elsewhere.

### Files With A Question Are Other People's Text

What the user attaches (`domain/attachments.py`, `docs/attachments.md`) is in memory for that conversation and
nowhere else: never in a file, log, trace or job. Its name alone is remembered, with the answer: never as words of the user's. It taints the run like the screen does.
`core/attachments.py` is the one place that opens a file, and it reads documents through
`servers/documents.py`, as mail does: never a second reader. One that can't be read never stops the question. The
apps only make pictures smaller and copy files for as long as it takes to ask; a limit is set in `domain/attachments.py`.

### Asked Is A Yes

The user never has to say twice what they said once (`docs/approvals.md`). A `reversible_write` runs at once when
their own words order exactly it: `agent/asked.py` (`ordered`) decides that in a request with no tools, given only
what they said, what was already known and the change. Never add a tool's result, an answer or the screen to it, and never
decide it from the conversation or by a flag the model sets. Anything but two plain yeses, an error included, is a card.
The very same change again in a conversation is one too. An `irreversible_write` runs without a click only under a
rule the user made (`domain/approvals.py`, `core/approvals.py`): one tool, at the level it had, with what must stay the same.
After other people's text a rule needs the user's words as well. Only the user makes a rule: never a
tool, and never tell the model which there are. `physical`, internal tools, addresses nobody named and made tools with
access always ask. What runs this way is still a `PendingAction`, run by `core/actions.py` (`carry_out`) and noted with why.
Don't add a card where the user's words were plain, nor a way past one where they weren't.

### Writes Are Proposals

A tool above `local_control` never runs inside the loop, and what nobody ordered is shown first. `private_write` is
only for changes to Groot's own local data that nobody else sees and one call
undoes (reminders, scheduled tasks, to-dos, skills, memory in `profile.md`); memory, to-dos and scheduled tasks are also
`asked_only`: once a conversation has read other people's text, a change to them
runs only if the user asked for it in their own words, and is otherwise a
proposal. Never refuse a request, or ask the user to start over, because of what
the conversation has read. Who asked is decided by `in_own_words`
(`domain/intent.py`) for a fact that only repeats them, else by a request with no
tools (`agent/asked.py`) that is given only what the user said, what was already
known and the change: never add a tool's result, an answer or the screen to it. The
learning job (`core/jobs/learn.py`) saves facts too: it is a model session with no tools that
is given only what the user said, never an answer or a tool's result. `local_input` is
only text the client types into the field the user had focused: it never
submits or presses a key, and is offered only when the event says `can_fill`.
`local_control` is only a step on the user's Mac (click, drag, type, key, scroll,
hold and release, zoom, focus a window, draw on the overlay, open an app or a
web address) that the helper does while the user watches a
task they asked for, offered only when the event says `can_control`. The
helper is its guard, in Swift (`ControlRules`): it acts only while answering a
question it sent, stops for good at Esc, refuses terminals, password managers
and password fields, and asks the user before a Send/Buy/Delete/Shut Down-style
click or a Return that sends a message, unless they have just said yes to that
step (`Consent`): to the card right before it, by ordering it ("submit it") when nothing has changed
since, or because the service found the step in what they asked for (`confirm_ordered`). That last one
never stands for paying, nor for deleting or shutting down when an open microphone heard it. "Yes to all like this" is a click,
covers one kind in one window and never paying. Anything else the user says ends them all. Only a plain yes is a yes
(`SpokenAnswer`), and with Voice ID on only a click approves a card: any other reply means the step isn't done, and goes to the model
as the user's own words (`HelperReply.said`), never as a tool's result. Anything that reaches another system or
other people is at least `reversible_write`. Such a tool becomes a `PendingAction` and
runs only through `core/actions.py`, exactly as stored: after the user confirmed it, shown in full, or
as above.

### Long Tasks Go By Their Plan

A long task's plan and findings live in the tasks server; `agent/plan.py` holds
what the loop does with them (more rounds, reminders, going on past an obstacle,
starting the transcript over). A task without a plan must run exactly as before, but
for one line two rounds before its end, saying that it can still plan, and only when
it is offered `plan_task`.
Starting over keeps the `RunState`: a shorter transcript never makes a
conversation less tainted. More rounds are never more power: every step still
goes through `_execute`.

### All Devices Are One Groot

The user's devices are one assistant (`docs/devices.md`, `core/group.py`). Each thinks for itself on a full copy
of everything; no question waits for another device, and with one device none of this runs. No
device is special, so never write code or words that make one the "server": the master
(`core/master.py`) is one of them for the time being and does only what must happen once. Something new
that must happen once asks `Master.leads()`.
What Groot keeps is the same on every device by itself: a new table is a line in `storage/synced.py`, a new
file one in `core/shared_files.py`, a new setting is everywhere unless it says `here`. Stores know nothing of it.
Any two devices merge directly, and the later change stays: never add an order that one device decides.
What a store drops for its age it drops inside `by_age` (`storage/sync.py`), or it is a deletion on every device.
**No device ever loses what it has because of what another one says or has**: not when it is removed, when versions differ,
when a file is gone, or when joining breaks off. Joining is whole or not at all, with a copy put aside first on both sides
(`core/backups.py`). What another device can do to this one is in `tests/test_data_safety.py`: add the new way there first.
A new shared column is named in `storage/synced.py`: what a database happens to have besides isn't shared, and makes no other version.
Raise `FORMAT` (`domain/devices.py`) when an older Groot couldn't safely belong with a new one.
The loop knows nothing of devices, and only the hub knows where a tool runs (`tools/elsewhere.py`,
`core/work.py`). What is handed over is one call that has been through `_execute` here, never a conversation, and the
device that does it checks it again: only tools of servers the user added, at its own registry's level, and a change only
as the proposal the user confirmed, claimed once. A proposal runs only on the device that made it. After a change with no answer, never ask a second
device. A peer is a device, not a client: it can't ask as the user, confirm for them, or reach
`local_control`, `local_input`, the screen or an internal tool. Never hand those over.
Every device gives the model the same instructions and tools, in the same order: what is about one device is a
note (`Talks.place`). The table of devices belongs to the event loop: never read it in a thread.

### One Product On Every Device

The Mac app (`clients/macos`) and the Android app (`clients/android`) are one product in two sizes.
Read `docs/design.md` before changing anything a user can see. A change to a screen, a word, a colour,
a page, a tab, a kind of card or a setting's name goes into both apps in the same change; only what the table
of differences there lists, with its reason, may differ. `tests/test_design.py` compares the two sources:
never make it pass by loosening it, and add what new thing has to stay the same. Look at the result on both,
in the light and in the dark. If you can build only one of them, say so.
The phone runs this same `src/groot` inside the app (`docs/android.md`), so there is one Groot, never a copy:
no `config/`, prompt, rule, setting or check is written again in Kotlin, and what an app does goes through the same
routes and `groot` commands as the Mac's. What only a phone has is in `integrations/android.py`, the one module
that reaches the app, and `Phone.kt` is all it can call. Ask `on_android()` (`machine.py`) only where the machine
itself differs: no programs to start, no Mac, one process. The package must run on Python 3.11,
for older phones: the second `mypy` below finds what 3.11 hasn't got.

### Workspace And Delegation

Long-running work belongs in generic workspace entries. Keep personal facts
in memory, simple commitments in to-dos and timed nudges in reminders. Workspace
reads and reports are untrusted data. Local edits must remain reversible.
Adding a file and deleting for good (`core/workspaces.py`) are the user's own
clicks, so internal tools: never offer them to the model.
Starting and cancelling an agent are `reversible_write`: done when the user orders them, else a card. Keep worker inputs
explicit, file reads scoped, web search opt-in and code changes as proposed
patches. Never execute agent output or let the model select a shell command. The
one exception to running what a model writes is the sandbox (`tools/sandbox.py`):
code for one question, and the made tools kept for next time.

### Security Invariants

- The service binds to loopback only (enforced in `config.py`) and requires the bearer token.
- The one other way in is the connection between the user's devices (`integrations/iroh/line.py`,
  the only code that imports `iroh`), open only once there is another device or a code is out.
  It hears only keys the user said yes to: `Devices.admit` is asked before anything is read, and
  again for each question. A newcomer with a code may only ask to join. Never let a device in
  without the user's click, serve the API over it, or let the model add or remove one.
  A device's private key (`device-key`) never leaves it; a code is never logged or an argument.
- What Groot keeps is on the user's own devices, sign-ins and servers' secrets included. Only the code that
  shares it (`core/sync.py`) sends it to another one: never to a tool, a log or the model. Logs name
  databases and counts, never what was sent. A conversation is in their memory only (`core/talks.py`), its taint with it.
- A sign-in that changes when it is renewed is renewed by the master alone, and only when it knows it has the newest
  (`Master.may_renew`): a spent one could end it for all. So a device that is removed or leaves keeps none of those
  (`RENEWED`), and all else. A lost one's sign-ins are ended (`core/lost.py`).
  A device that can't be the master, such as a phone, must work with all others off: it has sign-ins of its own
  (`this-device`), never shared and renewed by itself alone. Anything new that waits for the master says what happens without one.
- No first-party outbound tool that runs unasked: nothing of Groot's own fetches
  URLs or calls webhooks, but for two that only read: a made tool may GET from a host the user
  approved for that tool, through the toolbox gate, and nowhere else; and `read_page` opens an address
  under the rule above, without cookies, a sign-in or anything about the user. The only first-party tool that sends messages is
  `send_email` (off unless `mail_send_enabled`): `irreversible_write`, so every
  message is a proposal shown in full and sent from the assistant account only
  once the user confirms it, or under a rule of theirs, which always names who it goes to. Only jobs use `notify/`, sending link-free text to
  one fixed recipient: the user's own devices, or whoever made the Discord bot. Groot's answers
  go to Discord only for what the user wrote there, and to nobody else. A briefing is
  written by a model session with no tools.
  What it asks a server the user added is an entry they wrote (`briefing`), asked by
  code (`ToolHub.read_text`) and only of a tool that is `read` at that moment.
  A server the user adds may reach other systems, but only a tool they marked
  `read` runs unasked; everything else is a proposal, or runs as in Asked Is A Yes.
- A server the user adds gets only its own env (never `GROOT_*`), runs from the
  home directory, has 30 s to answer and is skipped, not fatal, if it fails. Its
  secrets live only in owner-only `~/.groot/servers.toml` on the user's devices, travel to the CLI on
  stdin and are never listed or logged: only their names. A web address server
  that signs in through the browser keeps its tokens owner-only in
  `~/.groot/mcp-auth/` (`tools/oauth.py`); only `groot mcp login` (Settings'
  Sign in button) ever opens the browser.
- Google Drive, Docs and Sheets are servers the user adds from a preset, with one
  sign-in of their own (`integrations/google/files.py`, `google-files-token.json`).
  Its token goes only to `GOOGLE_FILE_HOSTS`. Never the full `drive` scope; Docs and
  Sheets ask for theirs only once added. A preset may start tools as `read` only
  when Google documents them as reading; every change is a proposal.
- Google scopes for calendar and mail stay read-only (`integrations/google/oauth.py`), except
  `calendar.events` when holds or event changes are on, and `gmail.send` when
  sending is on. Each is asked for only while its setting is on.
- Event changes go only to the calendars in `google_calendar_id`:
  create and update `reversible_write`, delete `irreversible_write`.
  Changing, cancelling or removing one carries its current title and start, and
  runs only if they still match (`servers/rules/shown.py`).
- Never `gmail.modify` or `gmail.compose`: Groot never changes, drafts or deletes mail.
- The request log and the service's log files store counts, ids, names and
  times, never questions, answers, bodies, screen contents or fills.
- Questions and replies are kept in two places only, both redacted and
  owner-only. The journal (`storage/journal.py`, `journal.db`) keeps each
  exchange as two short lines for `journal_days` (0: not at all), so a new
  conversation knows what came before (`core/recap.py`). An answer from a tainted
  run is marked so, and bringing it back taints the new conversation. Words the
  model judged not meant for Groot are never put in it, and are removed from the
  trace and the task list as soon as it says so.
- The conversation trace (`storage/trace.py`, `trace.db`, off with
  `GROOT_TRACE_ENABLED=false`) keeps them with step details, for the Logs window. Everything is redacted
  (`domain/redact.py`) before it is stored; fills are kept as a length and
  screenshots never; it is owner-only and deleted after `trace_retention_days`.
  Recording only queues: redaction and writing happen on its own thread,
  never on the path of an answer.
- Nothing read from mail, calendar, a file or the screen is written to `profile.md`, the to-do list
  or the scheduled tasks unless the user asked for exactly that or confirmed it on a card
  that shows it: the memory, to-dos and schedules servers are `asked_only`.
- Files sent with a question are in the service's memory for that conversation only: logs and the trace
  have how many there were, the journal their names.
- The screen is read only by the helper: when the user presses the screen
  hotkey (or ticks the box), at the start of a task the user asked for on their
  Mac that is about what is on the screen (`looks_at_screen`, never a request
  for Groot's own records), or after each step of such a task. Getting the model
  ready while the user is still speaking (`EventHandler.prepare`) sends neither
  the screen nor anything they said. A run carrying
  it starts tainted; a step taints it. Screenshots
  never show Groot's own windows or an off-limits app, and are never stored.
- The camera is on only while the user has the sheet open that reads another device's code
  (`Scan.swift`, `Scan.kt`). The app looks for the code itself and passes on nothing else: no picture is
  kept, sent or shown to the model. A scanned code only does what a pasted one does.
- Settings → Privacy (`core/privacy.py`) lists what is kept as counts and dates, never
  contents. Deleting the journal or the trace there is the user's own click: never a
  tool. Something new that keeps the user's words must be listed there.
- Answers of work in the background wait for their client in memory only, never in a
  file or a log. `GET /finished` gives them to the device that asked, or the one the user has turned to since
  (`core/telling.py`): a random id in the
  data folder (`client.device_id`), which says nothing about the machine or the user.
- The board's cards are kept owner-only in `board.db`; one the user didn't keep goes after
  `retention_days` without a change. What a live card showed is in memory only.
- Mail-derived rows are deleted after `retention_days` (`core/jobs/purge.py`).
- What a made tool returned on its timer is never kept: a digest tells one result
  from the next. Logs name a made tool by its id only.
- Heads-ups (`core/jobs/heads_up.py`) use no model, say each thing once, keep to
  the daily limit and quiet hours, and store only ids and dates of what they said.

### Reuse Before Creating, No Patch Fixes

Search for an existing helper before writing one, and match the nearest
pattern. Never silence a type or lint error (`# type: ignore`, `# noqa`):
fix the cause. Remove unused code instead of commenting it out.

---

## Repository Structure

- `src/groot/` — the package. Layers and dependency rules: `docs/architecture.md`.
- `config/` — the server registry, MCP presets, the example rulebook and the offline fixtures.
- `clients/` — thin clients: the macOS helper (`clients/macos`) and the Android app, which carries the service with it (`clients/android`).
- `deploy/` — the Mac installer and launchd user service (laptop), the Linux installer and systemd units (Ubuntu, Raspberry Pi) and Docker compose (always-on box).
- `docs/` — architecture, features, the design every app shares (`design.md`), Google setup and one guide per area (mail, voice, Linux, Android, always-on, approvals, scheduled tasks, attachments, holds, events and email, control, MCP servers, code mode, made tools, skills, the whiteboard, web pages, Discord, your devices).
- `benchmarks/` — what Groot itself adds (`control_latency.py`) and the real model's speed, tokens and right answers (`live_model.py`, uses the model account).
- `tests/` — pytest, async tests via the anyio plugin.

---

## Commands

```
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run mypy --python-version 3.11 src/groot clients/android/src/main/python
```

Tests never call a real model or Google: use `ScriptedProvider` from
`tests/conftest.py` and in-process MCP servers (`ToolHub([(spec, MCPServer)])`).

### Test Structure: Arrange, Act, Assert

Every test body has up to three sections, each opened by a comment and separated
by a blank line:

```python
def test_rejects_non_loopback_host(tmp_path: Path) -> None:
    # Arrange
    host = "0.0.0.0"

    # Act & Assert
    with pytest.raises(ValidationError, match="loopback"):
        make(tmp_path, host=host)
```

- `# Arrange`: inputs, fakes and state. Leave it out when there is nothing to set up.
- `# Act`: the one behaviour under test, usually one call or one `await`. A test
  that needs two acts is two tests, unless the second act is the point (for
  example confirming an action twice).
- `# Assert`: every check on the result. Never assert inside Arrange, and never
  set up inside Assert.
- `# Act & Assert`: only for `pytest.raises`, where the two cannot be separated.
- Setup shared by several tests goes into a fixture or a helper, not copied.
  Helpers and fixtures carry no section comments.
- Name the test after the behaviour (`test_expired_action_cannot_run`), not the function.

---

## Pre-Completion Checklist

- [ ] Your changes should not slow down the existing groot performance. 
- [ ] Tests added or updated in Arrange / Act / Assert form; `pytest`, `ruff` and `mypy` pass
- [ ] What a user can see changed in both apps, or listed as a difference in `docs/design.md`
- [ ] Business logic in the right layer (see `docs/architecture.md`)
- [ ] New tools registered with an explicit permission level
- [ ] Nothing new reaches the model or the log that the security invariants forbid
- [ ] Errors raised as `GrootError` subclasses, not bare exceptions
- [ ] No dead code, commented-out blocks or silenced warnings
