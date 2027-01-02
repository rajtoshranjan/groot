# Groot: every feature

Groot is a personal assistant for one person. You ask it about your calendar
and mail by voice or by typing, it keeps your reminders and to-dos, remembers
what you tell it about yourself, can look at your front window and fill a field
for you when you ask, does things on your Mac while you watch ("open YouTube in
Chrome and play..."), and it sends you briefings and alerts. It answers only through rules you own, runs on your own Mac (or a
box you own), does what you tell it to, and asks before anything you didn't or that can't be undone.

Contents:
[Asking](#1-asking-groot) ·
[macOS helper](#2-the-macos-helper) ·
[Calendar](#3-calendar) ·
[Mail](#4-mail-and-your-rulebook) ·
[Reminders and to-dos](#5-reminders-and-to-dos) ·
[Notebook and background runs](workspace.md) ·
[Whiteboard](#8d-groots-whiteboard) ·
[Skills](#8e-skills) ·
[Holds](#6-calendar-holds) ·
[Memory](#7-memory-profilemd) ·
[Confirmations](#8-confirmations-writes-are-proposals) ·
[What you always allow](approvals.md) ·
[Briefings and alerts](#9-briefings-alerts-and-other-scheduled-jobs) ·
[Scheduled tasks](scheduled-tasks.md) ·
[Notifications](#10-notification-channels) ·
[Models](#11-ai-models) ·
[Google](#12-google-connection) ·
[Measuring](#13-measuring-and-tuning) ·
[CLI](#14-command-line-groot) ·
[API](#15-http-api) ·
[Running it](#16-running-it) ·
[Data](#17-your-data) ·
[Safety](#18-safety-and-privacy) ·
[Settings](#19-every-setting) ·
[Extending](#20-extending-groot) ·
[Not built](#21-not-built-on-purpose-or-yet) ·
[What each client can do](#22-what-each-client-can-do)

---

## 1. Asking Groot

| Feature | Description |
| --- | --- |
| **Voice questions** | Hold ⌥/ in the macOS helper, speak, let go. The answer is spoken back. |
| **Typed questions** | ⌥⇧Space opens the Groot panel; the answer appears under your question, and you can type a follow-up. Or run `groot ask "..."` in a terminal. |
| **One question on Linux** | `groot voice-ctl talk`, on a keyboard shortcut or a button: Groot listens at once and a pause ends the question. See [Linux](linux.md#talk-to-it). |
| **Voice ID** | Optional [on-device speaker check](voice.md#voice-id) for questions and corrections in conversation mode. Anyone can stop Groot. A confirmation card requires a click to approve. |
| **Conversation mode** | Arm with ⌥⇧/ and say “Groot” or “Hey Groot”. Follow-ups need no wake phrase until 20 seconds of silence, 30 seconds of talk that isn't meant for Groot, or a sleep phrase. Press again to disarm. See [Voice](voice.md#conversation-mode). |
| **Talking over music** | On a Mac with `GROOT_VOICE_MIC=apple`, whatever the Mac plays (music, videos, Groot's own voice) is taken out of what the microphone hears, so Groot hears you over it and never takes lyrics for a question. Sound from other devices in the room is still heard. See [Voice](voice.md#music-and-other-sound). |
| **Questions about your screen** | Hold ⌥⇧S instead of ⌥/, or tick "Include the … window" in the panel: the front window's text and a screenshot go with the question. Only when you ask. |
| **Filling a field** | "Fill this with my free slots on Thursday" types the answer into the field you had focused. Never submitted. |
| **Doing things on your Mac** | "Open Chrome, go to YouTube and play the new Veritasium video": Groot does it step by step while you watch, by voice or typed from the helper. Esc stops it at once. See [Controlling your Mac](control.md). |
| **Spoken answers from the terminal** | `groot ask --speak "..."` prints the answer and also says it aloud. |
| **Files and pictures** | Up to 5 with a question: photos, screenshots, PDF, Word, PowerPoint, Excel, text. The paperclip, a drop or a paste on the Mac, the paperclip or sharing on a phone, an attachment on Discord, `groot ask --file` in a terminal. For that conversation only, and never stored. See [attachments.md](attachments.md). |
| **Voice off** | **Speak Responses** in the menu (or Settings → Voice) turns Groot's voice off or on at once. Off, answers are only shown, in larger text and for longer, and you can still ask by voice. See [voice.md](voice.md#turning-the-voice-off). |
| **Answers you don't want to hear** | "Answer without speaking" shows the answer in the panel and doesn't read it aloud. |
| **Plain-language dates** | "Tomorrow", "Thursday", "since this morning" are worked out from the current date, time and your time zone, which are sent with every question. |
| **Follow-up questions** | Ask again within 5 minutes of an answer and Groot carries on the same conversation, by voice, typed or from the terminal: "What's on Friday?" then "And the second one?" Start with "new question" (or "new topic") to start fresh; saying only that just clears the conversation. **New Conversation** in the helper's menu, `groot new-conversation` and `groot ask --new` do the same. Ordinary follow-ups start fresh after 10 questions. An armed session continues across sleep and wake until you disarm or request a fresh conversation. An unfinished answer or a service restart clears the transcript. `GROOT_CONVERSATION_MINUTES` sets the window; 0 turns follow-ups off. |
| **Never guesses** | The model must look things up with its tools. If the tools can't answer, it says so plainly. |
| **Short, plain answers** | Plain text, no markdown, in as few lines as the question needs. |
| **Clear fallbacks** | If the model refuses, runs too long or can't finish within its tool-call limit (`GROOT_MAX_TOOL_ROUNDS`, default 8), you get a plain sentence saying so instead of nothing. |
| **Works in the background** | You never have to wait for Groot. What takes longer than 10 seconds (`GROOT_BACKGROUND_AFTER_SECONDS`), and making a tool from the start, goes on by itself: Groot says so, you ask or do something else, and it tells you once it is done. Asking the next question doesn't stop the last one either. Say "in the background" to have it do so at once. Up to three at a time; only steps on your Mac keep it in front, since there is one pointer. See [docs/control.md](control.md#work-in-the-background). |
| **Any client** | The helper, the CLI and an iPhone Shortcut all send the same event to the same service. Each is labelled (`voice`, `helper`, `cli`, `discord`, `phone`) in the usage log. |

## 2. The macOS helper

A small menu bar app in `clients/macos` (macOS 26, Apple silicon). It has no
Dock icon. It has a question panel and a Settings window.
The helper runs `groot` commands from this repo.

| Feature | Description |
| --- | --- |
| **Hold to talk (⌥/)** | Listens only while you hold the keys. If another app owns ⌥/, it uses ⌃⌥/. The menu shows which one it got. |
| **Conversation mode (⌥⇧/)** | Arm or disarm wake-word listening. “Groot” or “Hey Groot” wakes it. “Thanks Groot” puts it back to sleep. It keeps the conversation while armed. While it speaks, say “stop”, “wait” or “hold on” (or press Esc) and it stops and listens; noise and other people talking don't stop it. |
| **Settings…** | The same settings as `groot settings`, one page per topic, plus the helper's own **Appearance** (Match System, Light or Dark) and **Text size** (Standard, Large or Larger) under General, kept on this Mac. **Search** (⌘F) finds a setting on any page, and changes it there. Connections, limits and folders are together under **Advanced**. A switch or a menu applies at once; a field applies on Return (Esc puts it back), and the round arrow restores the default. Model names, the time zone, Whisper and Vosk models, the hold calendar, audio devices and `say` voices have a menu beside the field: models the provider lists for your key or server (`groot settings suggest`), the devices and voices on this Mac, or known values; you can still type any other. Each change restarts the affected local processes managed by the helper. |
| **Talk about your screen (⌥⇧S)** | The same, and the front window is captured the moment you press: its text (password fields skipped) and a screenshot. |
| **Shortcuts** | ⌥⇧T to-do list, ⌥⇧W Groot's board, ⌥⇧B buddy, Esc stops an answer. Any that another app owns gets ⌃ added; the menu shows the real keys. Hotkeys go through Carbon, so no other key you press is ever seen. |
| **On-device speech recognition** | Apple speech on Mac, Vosk or faster-whisper. Only the recognized question goes to the service. [Ubuntu and the Raspberry Pi](linux.md) share these engines where supported. |
| **English and Hindi** | `GROOT_VOICE_LOCALE`: `en-IN` by default, `hi-IN` for Hindi (add Hindi under System Settings → Keyboard → Dictation → Languages first). The speech model downloads the first time it is used. |
| **Sounds** | "Tink" when it starts listening, "Pop" when you let go (or pause, in a conversation), "Glass" and "Bottle" when a conversation starts and ends, "Basso" on an error. |
| **The seedling** | Groot's one character (round body, two leaves, dot eyes), and its leaves say what Groot is doing wherever it appears: raised and pulsing with your voice while listening, turning while thinking, bobbing with a talking mouth while speaking, wilted and brown on an error, a shrug when stopped. The menu bar icon, the buddy, the panel's header and the app icon are all the same drawing (`clients/macos/Sources/Seedling.swift`). |
| **Status icon** | The seedling in the menu bar, holding the pose for Groot's state, with the number of writes waiting beside it. |
| **The buddy (⌥⇧B)** | The seedling by your cursor, shown only while Groot is working, then hidden when Groot is idle. Clicks pass through it and it never takes focus. On by default; ⌥⇧B (or **Show Buddy While Working** in the menu) turns it off or on, and the choice is remembered. |
| **The Groot panel** | Questions, answers and confirmations appear in one panel at the top of the screen your pointer is on: a typed question and its answer, a write to review, a step to confirm, the to-dos and the last day's changes. It never brings the helper to the front, so the app you were in keeps your cursor, and a fill still lands there. Esc or a click elsewhere closes it, except while it waits for an answer to a question or a step. Its colours, type and buttons come from `clients/macos/Sources/Theme.swift`. |
| **Ignores accidental taps** | A hold shorter than 0.3 seconds is dropped silently. |
| **"I didn't catch that"** | Said out loud when it heard nothing it could recognize. |
| **Stop an answer (Esc)** | Esc stops the answer while it is being worked out or spoken, and skips any fill. Esc is claimed only while Groot is answering, so other apps keep it the rest of the time. Holding the talk keys again starts a new question and lets the last one finish in the background; only a task that has acted on your Mac ends. |
| **Errors where you asked** | A spoken question's problems are said out loud ("Groot could not answer…"); a typed one's appear in the panel under your question, ready to ask again. Never hidden. |
| **Typed questions (⌥⇧Space)** | For when you can't talk. "Include the … window" (named for the app that was in front when you pressed the keys) sends that window; it is read only if you tick it. Press ⌥⇧Space again to close the panel. |
| **Steps on your Mac** | When you ask Groot to do something on your Mac, the helper does each step (open an app or a web address, quit an app, click, drag within one window, type, press a key, scroll, move a window to another display; a labelled button or field is clicked by its name through Accessibility, not just a guessed pixel) and, once the screen has stopped changing, sends back a screenshot of the display that app is on. It brings the app it works in to the front for each step, on any display or desktop, and can look at or move windows to any display. A click-through green arrow marks where Groot acts without moving your mouse. Esc stops the task while Groot is answering. It refuses terminals, password managers, System Settings and password fields, hides those apps from its screenshots, and asks you (out loud and in the panel: **Do it** / **Stop**, answered by a click or in your own words: "yes", "no", or what to change; Return never says yes) before clicking a Send/Buy/Pay/Delete-style button (or dragging from or onto one) or pressing Return in a messaging or mail app. It asks once, and not at all when that step is what you told it to do; before paying it always asks. **Yes to all like this** covers the rest of that kind in that window. Needs Accessibility and Screen Recording. |
| **Fill the focused field** | When an answer comes with text to fill, the helper types it into the field you had focused when you pressed the hotkey: at the cursor, replacing any selection. It never presses Enter, Tab or any key, so you see it before anything is sent, and ⌘Z undoes it. |
| **Fill safety** | Refused in terminals (Terminal, iTerm2, Ghostty, Warp, kitty, Alacritty, WezTerm) and password fields. Line breaks are kept only in multi-line fields, and never in code editors with built-in terminals (VS Code, Cursor, Zed, Xcode, JetBrains). If the field lost focus, the text is copied instead. Apps that refuse typed text get it through their own Edit > Paste item, and your clipboard is put back. |
| **Changes in the Last Day** | A menu item: opens the board's **Activity** at what Groot changed in the last 24 hours, newest first under a heading for each day, with why each could run: you confirmed it, you asked for it, or you always allow it. |
| **To-do list (⌥⇧T)** | Your open to-dos in the panel, with the count in its title and overdue ones in red, each with a circle to tick it off. A ticked to-do stays struck through for a few seconds with **Undo** before it is marked done. ⌥⇧T or Esc closes it. The same list is in the board's **Today**. |
| **Tasks** | A menu item: opens the board's **Today**, with what Groot is doing, what goes on in the background (with **Stop**), what is queued and, folded away, the latest finished, each with your corrections, its progress notes and, for a long one, its plan and what each part turned up, then what it saved for later tasks. The same as `groot tasks`. |
| **Devices** | **Settings → Devices**: your machines with Groot on them, which are there, which is the master for now and what each can do. **Add a Device** with a code, which the new one can **Scan…** with its camera, and let it in, drag them into the order in which they become master, cancel work that waits for one, or remove one you still have or have lost. The same as `groot devices` ([Your devices](devices.md)). |
| **ChatGPT sign-in** | **Settings → Model**, once ChatGPT is the provider: whether you are signed in, with **Sign in with ChatGPT** and **Sign Out**. The same as `groot chatgpt-login` and `chatgpt-logout`. |
| **Permissions** | While Accessibility (fill, window text) or Screen Recording (screenshot) is missing, the menu offers **Allow Accessibility…** or **Allow Screen Recording…**. Without them everything else still works. |
| **Stable signing** | `clients/macos/make-cert.sh` creates a "Groot Local" signing certificate once, in your login keychain; builds signed with it keep their permissions. Without it the build is signed ad hoc and macOS asks again after each build. |
| **Icon** | The app icon is the seedling on a deep moss tile, each size drawn at its own size, rendered by `clients/macos/make-icon.sh` into `clients/macos/AppIcon.icns`, plus `docs/assets/groot-icon.png` (1024 × 1024) and `docs/assets/groot-social.png` (1280 × 640, GitHub's social preview). |
| **Self-test** | `Groot.app/Contents/MacOS/Groot --self-test` checks fill, control, window targeting, pointer events, spoken step confirmation rules and the board. Python tests cover endpointing. |
| **New Conversation** | A menu item: the next question starts fresh instead of following up on the last answer. |
| **Pending writes** | The menu bar shows how many writes are waiting, and the menu lists them under **Waiting for Your OK**. Choosing one shows it in full in the panel (what it does, whether it can be undone, every argument) with **Run**, **Always Allow…**, **Reject** or **Later**. Run needs a click: Return never runs a write. An answer that proposed a write says so, with **Review**. |
| **Starts everything** | At launch it starts the Groot service, and OCP when Groot uses it, unless they already run. The menu's first line says "Groot is ready", or which one is starting or failing. |
| **Keeps them running** | Restarts the service or OCP if it stops. After three quick failures it stops trying and says so in the menu, with the log file to check. |
| **Clean quit** | **Quit Groot** stops what the helper started. |
| **Open at Login** | A menu toggle. With it on, logging in to your Mac starts the helper, the service and OCP. |
| **Logs… → Conversations** | What happened, request by request, newest first. Each question (typed, spoken, a word to a running task, or a timer job that did something) starts with a plain-language summary ("Voice question, answered in 4.2 s, 2 model rounds and 3 tool calls."), then what went wrong or was slow (a failed tool, a retry, an error, a step past its time: 8 s for a model round, 3 s for a tool, 10 s for the whole request), then what you said and what Groot replied. Problems are highlighted and their cards start open. Open **Steps** to see each one with its time from the start and its duration: model rounds and what they chose, tool calls, proposals and your later decision on them (linked to the question that proposed them), words you said to the running task, queued requests, retries and warnings an SDK logged while answering. Open a step for its technical details (arguments, result, tokens, status). Search covers questions, replies, tool names, details and request ids; **Only problems** hides the rest. `groot timeline [--steps] [--search …] [--hours …] [--json]` shows the same in the terminal. It is kept in `trace.db` (owner-only) for `GROOT_TRACE_RETENTION_DAYS` (7) and is redacted before it is stored: keys, tokens, passwords, values under secret-looking names, card numbers and the part of email addresses before the @ are removed, long text is shortened, what Groot types into your field is kept only as a length, and screenshots are never kept. `GROOT_TRACE_ENABLED=false` turns it off. Recording costs under a microsecond per step on the reply path: a background thread redacts and writes. |
| **Logs… → Raw logs** | One window that follows every log as it is written: the service (`logs/serve.log`), the voice runtime (`logs/voice.log`), the helper itself (`logs/helper.log`) and OCP (`.ocp/ocp.log`), merged by time or one at a time. Filter by level or text, follow new lines, copy what is shown or reveal the files in Finder. Errors are red, warnings yellow. The files are readable only by you and are moved aside to `<name>.1` past 10 MB. They hold names, ids, counts and times (each request's outcome, tools, tokens and latency; each tool call's name, level and result; each step on your Mac by kind; services starting and stopping), never questions, answers, transcripts, tool arguments, screen contents or fills. The service logs at INFO, never DEBUG, since model SDKs log request bodies at DEBUG. |
| **Self-test** | `Groot.app/Contents/MacOS/Groot --transcribe <audio file> [locale]` transcribes a file without the microphone and prints the time taken. |
| **One installer** | `deploy/macos/install.sh` installs what Groot needs, writes `.env` with this Mac's time zone, signs you in to ChatGPT, builds the app and starts it. Run again, it updates and keeps your settings and data. See [Voice](voice.md#set-it-up). |
| **Built in the repo** | `clients/macos/build.sh` builds `clients/macos/build/Groot.app` (ignored by git). It records where `node` and `claude` are, since apps opened at login get a bare `PATH`. Rebuild after moving the repo or those tools. |

## 3. Calendar

| Feature | Description |
| --- | --- |
| **What's on** | "What's on tomorrow?" lists events in any range of up to 62 days (`rules__schedule`). |
| **Find events** | "When is the design review?" searches titles, attendees and locations (`rules__find_events`). |
| **Built-in calendar rules** | Cancelled events and events you declined are dropped before the model sees them. Groot tells the model how many each rule hid. |
| **Only safe fields** | The model sees title, time, location, other attendees and your response. Never descriptions, attachments, video-call codes or links. |
| **Local times** | All times are shown in your time zone (`GROOT_TIMEZONE`). |
| **Which calendars** | `GROOT_GOOGLE_CALENDAR_ID`, usually your own address, shared with the assistant's Google account. List several, comma separated, to read them as one calendar. |
| **Sample data** | With `GROOT_GOOGLE_SOURCE=fixture` (the default) it answers from `config/fixtures/calendar.json`, shifted to the current week, so you can try everything before connecting Google. |

## 4. Mail and your rulebook

| Feature | Description |
| --- | --- |
| **Mail questions** | "Anything from Ariel since this morning?" looks back up to 14 days, at most 50 messages (`rules__mail_digest`). |
| **Finding a message** | "Find the lease Sam sent in spring" looks by words, sender, subject or attachment, up to a year back, in the inbox only. |
| **Whole messages** | "What exactly did Ariel write?" opens the message, its whole conversation, or a file that came with it: PDF, Word, PowerPoint, Excel and text (`rules__read_mail`). Nothing is marked as read. Turn it off with `GROOT_MAIL_READ_ENABLED=false`. |
| **Your rulebook** | `~/.groot/rulebook.toml` (an example comes with `groot init`). Each rule matches by sender (exact address or `@domain`), words in the subject, or Gmail labels. All the matchers you set must match. |
| **Rule actions** | `ignore` (the model never sees it), `surface` (always mention it), `alert` (mention it, and notify you right away). |
| **First match wins** | Rules run in file order. Mail no rule matches is left for the model to judge. |
| **Edits apply at once** | The rulebook is re-read on every question; no restart needed. |
| **`groot rules-check`** | Validates the rulebook and lists every rule in order. |
| **Safety rule first** | Verification codes, one-time passwords, password resets, sign-in codes and 2FA messages are always dropped, whatever your rules say. A code in any other message or attachment is hidden. |
| **How the model judges** | Unmatched mail is mentioned only if it needs your action, a decision or a reply, changes your plans, or comes from someone named in your profile. Automated notices, receipts, marketing and FYI threads usually aren't. |
| **Only what is needed** | A list holds sender, subject, time and a 280-character snippet. A whole message is opened one at a time, and only if your rules let it through. Links, labels and text a sender hid never reach the model. |
| **Hidden counts** | Answers can say how many messages each rule hid. |
| **On/off** | The `gmail` server in Settings → MCP Servers, or `groot mcp off gmail` (on by default). |

## 5. Reminders and to-dos

For work across conversations, use the [notebook](workspace.md). Keep Markdown
documents, searchable sections and dependent items in spaces. Ask Claude Code
or Codex to research a question or draft a patch in the background. Confirm
the brief and files before it starts. You are notified when it ends; find the
report in its space. A run that was cut off can be picked up again.
To-dos and reminders can link to notebook items by id.

The board's **Notebook** lists every workspace and what is in it, drawn and
searchable. Make one there and add your own files, such as a resume: Groot reads
them when a task needs them and can attach them on your Mac ([more](workspace.md#your-own-files)).

| Feature | Description |
| --- | --- |
| **Set by asking** | "Remind me to call the bank tomorrow at 5" sets it straight away. No confirmation: reminders are Groot's own list on your Mac. |
| **Repeating reminders** | "Every weekday at 9", "every day at 7", "every Monday and Thursday at 18:30", "every 30 minutes", "every 2 hours". Daily and weekly ones keep their time across daylight-saving changes. Intervals are at least 15 minutes. |
| **A window for intervals** | "Every 2 hours from 9 to 6" fires only inside that window each day; a window can run past midnight. Without one, an interval fires around the clock. |
| **Until** | "…until Friday" ends a repeating reminder after that day. Cancelling one ends the whole series. |
| **Missed while asleep** | A repeat missed while the Mac slept fires once on wake, then carries on at its next time. |
| **To-dos from what you say** | "I'll send Ariel the deck Friday" goes on your to-do list, with a due time only if you gave one. Only from your own words: in a conversation that read mail, calendar or your screen, one you didn't ask for is shown to you first. |
| **To-do nudges** | One nudge ("To-do: …", spoken on the Mac like reminders) when a to-do is due. Overdue ones stay at the top of the list. |
| **Managing to-dos** | "What's on my list?", "I sent the deck" (done), "drop the deck one" (removed), or the ⌥⇧T panel or the board's **Today**, or `groot todos` and `groot todo-done <id>`. Done to-dos are deleted after `GROOT_RETENTION_DAYS`. |
| **List and cancel** | "What reminders do I have?" and "Cancel that reminder" work the same way. Or see them in the board's **Today**, each with when it comes and repeats, and cancel one with a click (with a few seconds to undo). From a terminal: `groot reminders` and `groot reminders cancel <id>`. |
| **Limits** | Up to 200 characters, links removed. Not in the past, at most a year ahead, accurate to the minute. |
| **Banner** | When due, a macOS notification titled "Reminder" (with the `macos` channel). |
| **Chime and voice** | It also plays a chime and says "Reminder: …" aloud in your chosen voice. Turn speaking off with `GROOT_REMINDERS_ALOUD=false`. Only reminders are spoken, never mail. |
| **On your phone** | [Connect Discord](discord.md), with or without a Mac banner. Answer the reminder there to move it. |
| **Exactly once** | Each reminder is sent once. If sending fails, it is retried the next minute. |
| **Checked every minute** | Reminders and to-do nudges need `GROOT_SCHEDULER_ENABLED=true` and a notification channel. Empty checks leave nothing in the usage log. |
| **Cleaned up** | Delivered reminders are deleted after `GROOT_RETENTION_DAYS`. |

## 6. Calendar holds

| Feature | Description |
| --- | --- |
| **Block time** | "Hold Friday 2 to 4 for the budget" puts a "Hold: …" event there. One you didn't ask for is shown to you first. |
| **List and remove** | "What holds do I have?" and "Remove that hold". The same goes for removing one. |
| **Only Groot's own events** | Every hold carries a marker. Groot refuses to change or delete any event without it. |
| **Limits** | At most 12 hours long, title up to 100 characters (links removed), not more than 5 minutes in the past. |
| **No invitations** | Holds are created with notifications off, so nobody gets an email. |
| **Opt in** | Off unless `GROOT_HOLDS_ENABLED=true`. `GROOT_HOLDS_CALENDAR_ID` sets which calendar. Turning it on asks Google for calendar write access, for that use only. |

### Events and email

| Feature | Description |
| --- | --- |
| **Create, move, cancel** | "Book the dentist Tuesday at 4", "Move my 1:1 with Ariel to Friday", "Cancel tomorrow's standup". Creating and moving happen once you ask; cancelling can't be undone, so it is always a proposal you confirm. |
| **Invites** | Guests get Google's invite, update or cancellation email; an event only you are on sends nothing. |
| **Send email** | "Email Ariel that the deck comes Friday" proposes the whole message, sent from the assistant account once you confirm it, or at once if you [always allow](approvals.md#what-you-always-allow) mail to Ariel. |
| **Answer in the conversation** | "Answer Sam that Friday works" keeps the reply in that conversation. It goes only to who the card names, and only if the message it answers has the subject you were shown. |
| **Only your calendars** | Changes go only to calendars in `GROOT_GOOGLE_CALENDAR_ID`; new events go on the first. |
| **Opt in** | `GROOT_CALENDAR_WRITES_ENABLED` and `GROOT_MAIL_SEND_ENABLED`, then sign in again. See [docs/events-and-email.md](events-and-email.md). |

## 7. Memory (`profile.md`)

| Feature | Description |
| --- | --- |
| **Your profile** | `~/.groot/profile.md`: who you are, your people and your preferences. You write it; it is read on every question, briefing and triage. |
| **Remembers your day** | A new conversation starts knowing what you asked today and, when you refer back ("is the domain we bought live?"), what Groot answered. Picked in code in under a millisecond, about 350 tokens, once per conversation. For anything further back the model looks it up (`recall__search`). Kept for `GROOT_JOURNAL_DAYS` (30); 0 keeps nothing and deletes what was there. Say "new question" to start without it. |
| **Learns as you talk** | Lasting facts you mention (your people, projects, routines, how you like things done) are saved under "Learned", with the day and that they were picked up from what you said, without you asking. It happens afterwards, on the timer: requests are set aside in code, and the rest are read together in one short model call, so it never slows an answer. A changed fact replaces the old one, and all learned facts together stay under 2,500 characters. Turn it off with `GROOT_LEARN_FROM_TALK=false`. Needs `GROOT_SCHEDULER_ENABLED=true`; without it, Groot saves facts while answering instead. |
| **Remembers on request** | "Remember that Ariel is my manager" is saved at once ("Noted: …"), also when the conversation has seen your screen or mail. |
| **Update, merge, forget and list** | "Merge the two about coffee" or "Ariel is now my director, update that" rewrites the facts in one step. "Forget that Ariel is my manager" removes the closest learned fact; "what do you remember about me?" lists them. All of it works at any point in a conversation. What you wrote yourself in `profile.md` is never changed. |
| **About you** | The first page of the board's **Notebook**: lists what Groot has learned, adds a fact in your own words and forgets one (with a few seconds to undo), or opens `profile.md`. The same from a terminal: `groot memory`, `groot memory add "…"`, `groot memory forget <id>`. Forgetting here removes exactly that fact, never a similar one. |
| **Settings → Privacy** | Everything Groot keeps about you in one place: facts, to-dos, reminders, the tools Groot made, workspaces, past conversations, the timeline, finished tasks and mail records, with how many, the oldest, how long they stay and in which file. Delete all past conversations or the whole timeline, after a card that says what goes; **Show on the Board** opens the ones you can look through there. The same from a terminal: `groot privacy`. |
| **Why Groot knows something** | Each learned fact says since when, and whether you asked for it ("asked") or it was picked up from what you said ("learned"): in `profile.md`, in **About you** on the board and in `groot memory`. "Why do you think that?" gets the same answer, with your own words while the journal still has them. Facts saved by an older version show only the day. |
| **Only from you** | It only remembers facts you state yourself, up to 300 characters, links removed, never the same fact twice, at most 200 learned facts. |
| **Others' text needs your yes** | Once a conversation has read mail, calendar or your screen, Groot checks each change to memory against what you said. If you asked for it, it is done. If you didn't, or it would save something you never said, you see the exact change first and nothing is saved until you click Run. Learning reads only your own words, never Groot's answers, and never keeps passwords, codes or card numbers. |

## 8. Confirmations (writes are proposals)

| Feature | Description |
| --- | --- |
| **Confirmed writes** | Anything that changes things other people can see (holds, and every tool of a server you added that you haven't marked read) becomes a proposal. It runs once you say so, and telling Groot to do it is saying so. |
| **You asked, so it's done** | A change that can be undone (`reversible_write`) runs at once when your own words order exactly that. A separate request to the model checks it, given only what you said and the change, never what others wrote. What you didn't ask for, what would surprise you and what can't be undone is shown first. The very same change twice in a conversation asks. `GROOT_ACT_WHEN_ASKED=false` shows every change first. |
| **What you always allow** | **Always Allow…** on a card, Settings → **Approvals** or `groot approvals`: a rule for one tool, with what has to stay the same, such as who an email goes to. Groot can't make one. After reading other people's text it also needs you to want it now. |
| **Shown in full** | Every proposal lists the tool, its permission level and every argument, in a fixed order (what it is, then start and end, then the rest). A date-time is also written out in words, above the exact value that runs. |
| **Says which event** | A proposal to change or cancel an event, or remove a hold, shows that event's title and start as they are now, not just an id. If the event no longer matches when you confirm, nothing is changed. A proposal that leaves out what it needs is not made at all. |
| **Run exactly as shown** | Confirming runs the stored call exactly; the model is not asked again. |
| **The conversation knows** | Once you run or reject a proposal, Groot hears which and whether it worked, not what the tool said, with your next question. |
| **Where to confirm** | The helper's panel (**Run** / **Reject**, from the menu or the answer), or `groot actions`, `groot confirm <id>` (`--yes` skips the prompt, `--always` allows all like it), `groot reject <id>`. |
| **Expiry** | Unconfirmed proposals expire after `GROOT_ACTION_TTL_MINUTES` (30). One from a [scheduled task](scheduled-tasks.md) waits a day. |
| **Re-checked when you confirm** | It refuses if the tool has gone, its permission level has changed, or the proposal expired. Two confirmations at once can't both run. |
| **History** | `groot history` (or **Changes in the Last Day** in the helper's menu) lists everything Groot changed, oldest first: reminders set or cancelled, to-dos added, ticked off or removed, facts remembered, picked up or forgotten, fields typed into, and the holds, events and email you confirmed, asked for or always allow. One of those that failed is listed too, marked as failed. `--days N` looks back up to `GROOT_RETENTION_DAYS`; the menu opens the last 24 hours on the board, where you can choose 7 or 30 days. |
| **Steps aren't history** | Clicks and keys during a task change nothing Groot keeps, so `groot history` doesn't list them; the usage log counts them by tool name. |
| **History keeps no text** | For writes that ran without asking, Groot logs only the kind of change, when, and the id of what changed. The text is looked up live, so a reminder you cancelled, a to-do you finished or a fact you made Groot forget shows as "(no longer listed)": forgetting really forgets. Fills show only "Typed into a field". Confirmed writes show what ran, from the proposal you confirmed. Entries are deleted after `GROOT_RETENTION_DAYS`. |
| **Permission levels** | `read`, `private_write` (Groot's own local data: reminders, to-dos, memory), `local_input` (text the helper types into your focused field, never submitted) and `local_control` (steps on your Mac during a task you asked for, guarded by the helper) run straight away. `reversible_write` runs when you told Groot to do it, and needs confirmation otherwise. `irreversible_write` needs it unless a rule of yours allows it, and `physical` (devices) always does. After reading other people's text, a change to memory, to-dos or scheduled tasks you didn't ask for needs it too, and every proposal made then says so. |

Everything about it: [approvals.md](approvals.md).

## 8b. MCP servers (Jira, Slack, GitHub, anything)

| Feature | Description |
| --- | --- |
| **Google Drive, Docs and Sheets** | **Add Server** → **Google Drive, Docs and Sheets**, then sign in. "Find the budget sheet and add October", "summarise the design doc in my Drive", "save this as a Google Doc". Reading runs at once; every change is shown to you first. See [google-drive.md](google-drive.md). |
| **One list** | Settings → **MCP Servers** shows every server Groot uses: its own (rules, memory, reminders, to-dos, workspace, desk, computer) and the ones you added. Turn any of them off. |
| **Add any MCP server** | **Add Server** → a preset (Jira and Confluence, Slack, GitHub, Web search) or **Custom**: a command on this Mac or an https web address, with tokens as environment values or headers, or **Signs in through the browser** for one that logs in with OAuth: saving opens the browser, and its card shows the sign-in. |
| **Asks first by default** | Every tool of a server you add is a proposal until you mark it. **Test** starts the server and lists its tools; choose **Runs at once (only reads)** for the ones that only read. |
| **Always untrusted** | Results from servers you add count as other people's text: after reading them, a change to memory or to-dos you didn't ask for is shown to you first. Long results are cut at 20,000 characters. |
| **Many tools without slowing down** | Past about ten tools, the model sees one line for each and calls them from code it writes, in a sandbox with no files, network or access to your data. It can page through a long list and return only the answer. Every call keeps its level: a tool that asks first still asks. On by default; `code_mode` turns it off. See [code-mode.md](code-mode.md). |
| **Web search** | The **Web search** preset lets Groot look things up through Exa, with no key. Your search words go to Exa. It searches only; the results that matter are opened as [web pages](#8f-web-pages). See [mcp-servers.md](mcp-servers.md#web-search). |
| **Kept apart** | A server you add gets only its own environment, has 30 seconds to answer, and if it fails to start it is skipped and logged: Groot keeps running. |
| **Secrets** | Kept only in `~/.groot/servers.toml` (owner-only). Shown as names, never values. Leave a value blank when editing to keep it. |
| **Takes effect** | The helper restarts the service after a change. Otherwise restart `groot serve`. Guide: [mcp-servers.md](mcp-servers.md). |

## 8c. Tools Groot makes for itself

| Feature | What it does |
| --- | --- |
| **Makes what is missing** | Ask for something Groot can't do yet ("what's the rupee at against the dollar?") and it writes a small tool for it, checks it, runs it and keeps it. The next time, in any conversation, it just runs. One new tool per question at most. |
| **Written by a stronger model** | The model that answers is quick; the one that writes tools is the strongest your account has, on high effort. Or pick another: Claude Code, Codex or any provider, with its model and effort, in Settings → Made by Groot. It gets another go when its script fails. Takes 15 to 30 seconds for a small tool; other answers stay as fast. |
| **Asks before anything new** | A tool that needs a website or a folder waits for your yes on a card that names each one and shows the script. **Run** saves it, runs it and shows the result. One that only works with what Groot already has is saved without a card, unless Groot has just read mail, a page or your screen. Changing the script of a tool with access asks again. |
| **Reads only** | A made tool can read the exact websites (https, no sign-in, no key) and the text files in the folders you approved, and use Groot's own tools under their usual rules. It has no other way out: it runs in the sandbox of [code mode](code-mode.md). Anything it wants to send or change outside Groot still asks every time. |
| **On a timer** | "Every weekday at 8 tell me ..." is a briefing of your own. "Tell me when ..." looks again every 15 minutes or more and writes only when there is something, never in quiet hours and at most 6 times a day. Needs `GROOT_SCHEDULER_ENABLED` and a notification channel. A tool that changes anything can't have a timer. |
| **Tools on the board** | Every tool with what it does, what it may reach, its runs, timers and script. Turn one off, take a website or folder away, go back to the script before, cancel a timer, or delete one (with a few seconds to undo). The same from a terminal: `groot tools`. |

Everything about it: [made-tools.md](made-tools.md).

## 8d. Groot's whiteboard

| Feature | What it does |
| --- | --- |
| **Shows instead of telling** | When seeing beats hearing, Groot draws on its board and says only the point of it: tables, big numbers, bar, line, area and pie charts, timelines, flows, sketches, lists and text. Ask ("chart that", "put my week on the board") or leave it to Groot. A follow-up redraws the same card. |
| **The board (⌥⇧W)** | A sheet of glass at the side of the Mac's screen. It comes in when Groot draws (**Open When Groot Draws** in its menu turns that off), never takes the keyboard, opens where you left it and stays, empty or not, while Groot thinks, draws and works on your Mac, until you put it away. Or say "open the board" and "close the board". |
| **Live cards** | A card can name a tool that reads, or one Groot made, instead of holding text. Groot's code fetches it, again every minute while you look (every five for a server you added or a made tool) and as soon as Groot changes something there. The model never reads or writes the data, so a long list costs no more than a short one. |
| **Keep or clear** | Pin a card to keep it. Take one off, or all you don't keep, with a few seconds to undo. |
| **Today, Notebook, Tools, Activity** | Always there beside the cards. **Today**: to-dos, reminders and tasks. **Notebook**: what Groot knows about you, and your workspaces. **Tools**: the ones Groot made. **Activity**: what every tool returned in the last week, what Groot changed and the tokens it used. Tick off, add, cancel and delete right there. No model is asked. |
| **Nothing runs on it** | Cards are plain data the helper draws: no web page, no script, no picture from the internet, and a link shows its whole address before it opens. |

Everything about it: [board.md](board.md).

## 8e. Skills

| Feature | What it does |
| --- | --- |
| **Learns how you want things done** | "From now on, start my reports with the numbers" is kept as a skill: a title, when to use it, and the steps. Groot goes by it in every later conversation. |
| **Works them out by itself** | When something took finding out (a step failed before one worked, you corrected it, it took many steps), Groot keeps how it was done. This happens once you have been quiet for a minute, so no answer waits for it. Turn it off with `GROOT_LEARN_SKILLS=false`. Needs `GROOT_SCHEDULER_ENABLED=true`. |
| **Asks when others had a say** | What it worked out after reading mail, a page or your screen, and any change to a skill you wrote, is a draft. It does nothing until you press **Keep**. |
| **Skills on the board** | Under **Tools**: read one, change it, write a new one, turn it off, go back to how it was, or delete it (with Undo). The same from a terminal: `groot skills`. |
| **Gives no new powers** | A skill is only text. Every step it describes goes through the usual checks, and what asks first still asks. |
| **SKILL.md** | `groot skills add` takes the files other assistants use, and `groot skills show` prints one. |

Everything about it: [skills.md](skills.md).

## 8f. Web pages

| Feature | Description |
| --- | --- |
| **Reads an address** | "What does this say about refunds? example.com/terms". Articles, docs, PDF and Office files, plain text, a GitHub repository or file, and the transcript of a YouTube video with captions. On by default, on every device; **pages** in Settings → **MCP Servers** turns it off. |
| **Only what is asked** | A long page comes in parts, or only as the passages with certain words, and with its links when Groot wants to go on from there. |
| **Asks before an address nobody named** | Before Groot has read other people's text it opens any address. Afterwards only one that you, your screen, a page or a search result named, letter for letter. Any other becomes a card with the whole address: **Run** opens it and the answer goes on. |
| **Reads only** | https and the public internet only: no sign-in, no cookies, no form, no script, nothing on your own network. What a page says is other people's text. |
| **Keeps nothing** | A page stays in memory for 15 minutes, never on disk. Guide: [web-pages.md](web-pages.md). |

## 9. Briefings, alerts and other scheduled jobs

All need `GROOT_SCHEDULER_ENABLED=true`. Any job can be run now with
`groot run-job <job>`.

| Feature | Description |
| --- | --- |
| **Scheduled tasks** | "Every weekday at 8, tell me what came in overnight that needs me": at that time Groot does it, with the tools it has then, and tells you how it went. What you ordered runs, any other change waits for your yes. Never done twice; once when the computer slept through it. In the board's **Today** and `groot schedules`. See [scheduled-tasks.md](scheduled-tasks.md). |
| **Morning briefing** | Daily at `GROOT_BRIEFING_TIME` (07:30; empty turns it off): today's events in order, to-dos and notebook items due today or overdue, then the mail that matters. At most 15 lines, no links. |
| **More in the briefing** | Have it ask the servers you added too: the weather, reviews waiting for you, tickets due. `groot mcp brief NAME TOOL TITLE KEY=VALUE…`, or the sunrise button beside a tool in Settings → MCP Servers after **Test**. Only for tools you marked as reading. One that doesn't answer is named, and the rest still comes. See [mcp-servers.md](mcp-servers.md#in-the-morning-briefing). |
| **Briefing is safe to write** | Groot gathers the data itself; the model that writes the text has no tools at all. |
| **Briefing covers the gap** | Mail since the last briefing that was sent (or the last day). |
| **Mail alerts** | Every `GROOT_ALERT_INTERVAL_MINUTES` (10; 0 turns it off): one notification per message an `alert` rule caught, sender and subject only, each message once. No model involved. |
| **Heads-ups** | Checked every 15 minutes: to-dos and notebook items due by tomorrow, notebook items that became overdue, two events at the same time in the next two days, a briefing that failed today, and a server you added that didn't start. One short message titled "Heads up", never read aloud, no model involved. |
| **Without interrupting** | Each thing is said once, and not at all if the briefing covered it or you wrote it down today. At most `GROOT_HEADS_UPS_PER_DAY` messages (3; 0 turns them off), an hour apart, none in `GROOT_QUIET_HOURS` (22:00-08:00) and none while you are in an event. Reminders you set still arrive on time. |
| **Reminders** | Reminders and to-do nudges, and how a background run ended, checked every minute ([section 5](#5-reminders-and-to-dos)). |
| **Nightly clean-up** | At 03:00, deletes old alert and heads-up records, old proposals, old history entries and scheduled tasks that are over (after `GROOT_RETENTION_DAYS`). |
| **Sleep-friendly** | A run missed while the Mac slept fires once on wake, not once per missed run. A failing job never stops the others. |

## 10. Notification channels

Select banners in **Settings → Notifications** or with `GROOT_NOTIFY_CHANNEL`. Discord
needs no selecting: once connected, it gets everything too. Each receives
briefings, mail alerts, heads-ups, reminders, to-do nudges and how background
runs ended. The model cannot choose a
destination. Groot strips links from every message. `groot notify-test`, or
**Test All** on the Mac's Notifications page, tests all of them and says
how each one did; **Test** beside one, or `groot notify-test discord`, tests
only that one. See [delivery and retries](always-on.md#1-choose-where-notifications-go).

| Channel | Description |
| --- | --- |
| **`macos`** | A banner on the Mac running Groot. Reminders also chime and are read aloud in the voice that reads your answers (`voice_tts`); Maya, Svara, Veena and Indic Parler are too big to load twice, so there the system voice reads them. |
| **`linux`** | The same on an Ubuntu desktop or a Raspberry Pi running Groot. The banner needs a desktop session: without one, connect Discord too, and reminders are still read aloud. See [Linux](linux.md#reminders-and-notifications). |
| **Discord** | Free. Your own bot messages you, and you can answer it ([Discord](discord.md)). Used whenever `GROOT_DISCORD_BOT_TOKEN` is set. |
| **`none`** | No banner. Without Discord either, nothing is sent; briefings are still recorded as not sent. |

### Talking to Groot on Discord

| Feature | Description |
| --- | --- |
| **Like typing at your computer** | Send your bot a direct message: the same conversation, tools and rules, but for controlling the computer, its screen and fields. Attach files and pictures to ask about them. |
| **Only you** | It answers whoever made the bot, in the private chat. Anybody else, and any server, gets no reply. |
| **Run and Cancel** | Email, calendar changes and other writes are shown in full with two buttons. They work on what was proposed at the computer too, and after a restart. |
| **Answering a notification** | Write right after it, or reply to an older one, and Groot knows what you mean: "again at 6". |
| **Never waits** | A new message is answered while the work before it goes on in the background. `/stop` ends it, `/new` starts a new conversation, `/waiting` shows what waits for your OK. |
| **While the computer slept** | What you wrote is answered when it wakes, and Groot takes into account when you wrote it. |
| **No links** | Addresses in answers are shown as text, so Discord never opens one by itself. |

## 11. AI models

| Feature | Description |
| --- | --- |
| **Claude on your subscription (OCP)** | Uses your Claude Pro/Max plan through OCP, set up inside this repo (`deploy/ocp/`, [docs/ocp.md](ocp.md)). It runs on this Mac only, with all of Claude Code's own tools turned off and no conversation history saved. |
| **Anthropic API** | `GROOT_LLM_PROVIDER=anthropic`, model `claude-opus-5-5`, with prompt caching and server-side fallback. Key from `ANTHROPIC_API_KEY` or `ant auth login`. |
| **ChatGPT on your subscription** | `GROOT_LLM_PROVIDER=chatgpt`, the default: OpenAI models on your ChatGPT Plus or Pro plan, no API key. Sign in once with `groot chatgpt-login`; Groot renews the sign-in by itself. Default model `gpt-6.1-terra` (`GROOT_CHATGPT_MODEL`); Settings → Model lists the models your plan offers once ChatGPT is the provider. Plus usage is shared with ChatGPT and Codex in a five-hour window; when it runs out, Groot says so. Uses OpenAI's [Sign in with ChatGPT](https://developers.openai.com/siwc/token-sharing-open-source) for open-source apps. |
| **OpenAI API** | `GROOT_LLM_PROVIDER=openai` with `GROOT_OPENAI_MODEL`. |
| **Any compatible server** | `openai_compatible` works with OCP, LM Studio, Ollama, vLLM or llama.cpp: plain http to this Mac, or https elsewhere. |
| **Backup models** | `GROOT_BACKUP_MODELS`: who answers, in your order, when the model you chose can't: its limit is reached, it is down, or its sign-in ran out. The next one goes on from where the conversation or task is, so nothing is done twice, and you are told once, under the answer. Your chosen model is asked first again a few minutes later. Each is a provider, or `provider/model` for another of its models: `anthropic, chatgpt/gpt-6.2-sol`. A model that declines to answer isn't asked around for another opinion. |
| **Effort** | `GROOT_EFFORT`: `low` (default), `medium`, `high`, `xhigh`, `max`. |
| **Model bakeoff** | `groot bakeoff questions.txt --providers anthropic,openai` asks every question of each model and writes a report with answers, speed, tokens and the tools used, ready to grade. Nothing it proposes can run. |

## 12. Google connection

| Feature | Description |
| --- | --- |
| **Assistant account** | Groot signs in as a separate Google account that you share your calendar with and forward mail to ([docs/google-setup.md](google-setup.md)). |
| **`groot google-login`** | A one-time sign-in in your browser, with only the access your settings need. |
| **Read-only by default** | Calendar and Gmail read-only. Calendar write access only when holds or event changes are on; permission to send mail only when sending is on. Never permission to change, draft or delete mail. |
| **Google's official servers** | Talks to Google's own Calendar and Gmail MCP endpoints, which are entries in the registry (`google_calendar`, `gmail`) behind the rules server: shown in Settings → MCP Servers with their sign-in, never offered to the model. |
| **Token kept apart** | Only the rules server process holds the Google token. It is refreshed automatically and stored readable only by you. |
| **Kill switch** | [How to cut Groot off](kill-switch.md): remove the filters and share, revoke the app, delete the token and the model's access. |

## 13. Measuring and tuning

| Feature | Description |
| --- | --- |
| **`groot stats`** | Week by week: questions you started, voice questions, follow-ups, tokens, typical speed. |
| **`groot perf`** | Where the time goes, stage by stage: the model's rounds, each tool, Mac steps, and voice's pause and speech to text. Lists the slowest questions and what would help. `groot ask --timing` shows one answer's breakdown. Names and milliseconds only. See [performance.md](performance.md). |
| **Label your mail** | `groot label-mail --days 7`: mark recent mail surface or ignore with one key each. |
| **Score the triage** | `groot eval-mail` compares Groot's picks with yours and shows every disagreement with its reason. Target: 27 of 30. |

## 14. Command line (`groot`)

| Command | What it does |
| --- | --- |
| `tokens` | Token usage by day, activity and model (`--days N`, `--json`), on the machine the service runs on. Also in the board's **Activity**. |
| `settings` | Lists settings and engine choices. Use `--json`, `set NAME VALUE` or `unset NAME`. With several devices a change is for all of them; `set --here NAME VALUE` is for this one only. |
| `mcp` | MCP servers, Groot's own and yours: `list`, `add NAME -- CMD…` or `--url URL` (with `--env`/`--header KEY`, asked without echo), `--oauth` for one that signs in through the browser, `login NAME` / `logout NAME` to sign in to it or forget that (`--here` for a sign-in this device keeps to itself), `tools NAME` to start it and list its tools, `level NAME TOOL read`, `brief NAME TOOL TITLE KEY=VALUE…` and `unbrief NAME TITLE` for the morning briefing, `on`/`off`, `remove`, `presets`. |
| `voice` | Runs voice on this machine. `--armed` listens for the wake phrase at once. |
| `voice-id <action>` | Learn, test, list (`status`), remove or forget microphone profiles locally. Use `on` and `off` to switch protection. |
| `voice-ctl <action>` | Drives it: `talk` (one question, ended by a pause), `arm`, `disarm`, `toggle`, `stop` or `status`. |
| `voice-setup` | Downloads the selected speech models; voice also does this itself when it starts. |
| `voice-devices` | Lists microphones and speakers. |
| `init` | Creates the data folder, API token, `profile.md` and an example `rulebook.toml`. |
| `serve` | Runs the service on `127.0.0.1:8765`. |
| `google-login` | Signs in to the assistant's Google account. |
| `chatgpt-login` / `chatgpt-logout` | Signs in with ChatGPT to use your plan for the model, or revokes that sign-in and deletes its tokens. `--here` keeps the sign-in on this device alone, as the app on a phone does. |
| `rules-check` | Validates and lists your mail rules. |
| `notify-test` | Sends a test to each selected banner and to Discord, and reports each result; name one to test only it (`--json`). |
| `quiet-hours` | What still arrives during your quiet hours, and what waits. |
| `ask "…"` | Asks a question (`--speak` to hear it, `--client` to label it, `--new` to start fresh instead of following up, `--session` to follow up however long the pause, `--timing` to see where the time went, `--file PATH` to send a file or picture with it, up to five times, `--steer` to say it to the running task (stop, pause, continue, a correction, "then …"), `--background` to let it go on alone when a client on this machine can tell you the answer; `--screen <file>`, `--fill`, `--control`, `--make-way` and `--json` are for the helper). |
| `new-conversation` | Makes the next question start fresh. |
| `actions` | Lists pending writes (`--json` for the helper). |
| `confirm <id>` / `reject <id>` | Runs or drops a pending write. `confirm --always` also allows all like it from now on, `--same NAME` says what must stay the same for that. |
| `approvals` | What you [always allow](approvals.md#what-you-always-allow) (`--json`). `add <tool>` with `--same NAME=VALUE` for what must stay the same, `remove <id>`. |
| `schedules` | What Groot does [later, by itself](scheduled-tasks.md) (`--json`). `run`, `pause`, `resume` or `cancel` one by id. |
| `history` | What Groot changed (`--days N`, default 7; `--json`). |
| `todos` | Lists your open to-dos (`--json` for the helper). |
| `tasks` | Queued, running and recent tasks with their corrections and progress notes, and saved context (`--json`). `tasks stop <id>` stops one that goes on in the background. |
| `todo-done <id>` | Marks a to-do done. |
| `reminders` | Lists the reminders still to come (`--json` for the helper). `reminders cancel <id>` cancels one, with all its repeats. `reminders next` says when the next one is, or the next timed to-do, and `reminders ring` says what is due, unless another device does: a phone's alarm runs both. |
| `memory` | What Groot has learned about you: list, `add "…"` or `forget <id>`. |
| `timeline` | Questions, replies and what went wrong, redacted (`--steps`, `--search`, `--hours`). `--outputs` lists only what each tool returned. |
| `tools` | The tools Groot made: list (`--json`), `show`, `on`, `off`, `back`, `delete`, `restore` a tool by id or name, `remove-access <tool> <site or folder>`, `cancel-timer <id>`. |
| `skills` | How things are done for you: list (`--json`), `show`, `keep`, `on`, `off`, `back`, `delete` or `restore` one by id or title, `add` one from a SKILL.md or stdin, `save` one from a line of JSON on stdin (for the apps). |
| `tokens` | Tokens used per day and model over `--days` (`--json`). |
| `privacy` | What Groot keeps about you, how much and for how long (`--json`). `delete journal` or `delete trace` empties one for good on all your devices, and `delete backups` what was on this one before it shared it with them, after asking. `bring-back` adds what is in those copies and no longer here. |
| `devices` | Your devices, which are there, which is the master and what waits for one (`--json`). `add` shows a code for a new one and asks to let it in; `join` takes that code on the new one (`--add` brings along what it knows, `--replace` leaves it out), and `stop-joining` calls that off. `order <names>` says which becomes master first, `cancel <id>` drops an agent run that waits. `replaced` lists what a later change on another device replaced, and `put-back <id>` puts one back. `remove <name>` removes one, with `--lost` if you no longer have it, and `leave` takes this one away. `accept` and `refuse` are for the helper ([Your devices](devices.md)). |
| `board` | What is on Groot's whiteboard (`--json`; `--watch` prints it again on every change, for the helper). `keep`, `let-go`, `remove`, `restore` or `refresh` a card by id, `clear` what you don't keep. |
| `workspace` | Your workspaces and what is in them (`--json`). `show <id>` prints a document or a part of one, `find <words>` searches everything in them, `new <title>` makes one, `add <workspace> <files>` keeps copies of files in it, `delete <id>` deletes a document or a whole workspace for good, after asking. |
| `run-job <job>` | Runs `morning_briefing`, `mail_alerts`, `heads_up`, `reminders`, `made_tools`, `scheduled_tasks`, `learn`, `skills` or `purge` now. |
| `stats` | Weekly usage (`--weeks N`). |
| `perf` | Where the time goes (`--days N`, `--slowest N`). |
| `backlog` | Writes the performance backlog (`--watch` refreshes it every 15 minutes). |
| `label-mail` / `eval-mail` | Label mail, then score triage. |
| `bakeoff <file>` | Compares models. |
| `client-settings` | Prints the settings the helper needs. |

## 15. HTTP API

Local only, and every route except `/health` needs the bearer token from
`~/.groot/api-token`.

| Route | What it does |
| --- | --- |
| `GET /health` | Is the service up. |
| `POST /events` | Ask a question (up to 4000 characters), optionally with a `screen` capture, `attachments` (a `name` and its `data` as base64, 5 at most), `can_fill` and `new_conversation`. `away` says that you can't see the Mac, `about` quotes the message of Groot's you are answering. With a `device` that asks for finished work, a long one goes on in the background (outcome `background`). Returns the answer, any proposals and any `client_actions` (a fill). |
| `POST /events/stream` | The same for a voice client: a JSON line for each sentence as it is written, then the result. |
| `POST /conversation/prepare` | Says a question is coming, never its words, so the model gets ready. |
| `POST /voice/heard` | Says how loud the user was heard, or with Voice ID whether they were recognized, never their words, and answers whether this device replies or another. |
| `POST /conversation/reset` | The next question starts fresh. |
| `GET /actions` | Pending proposals. |
| `POST /actions/{action_id}/confirm` | Run one exactly as shown. With `always`, allow all like it from now on: `same` names what must stay the same, or is left out for what is suggested. |
| `POST /actions/{action_id}/reject` | Drop one. |
| `GET /approvals` | What you always allow, how often each was used, and the tools you could. |
| `GET /approvals/offer/{action_id}` | What could stay the same in all changes like a pending one. |
| `POST /approvals` | Always allow a `tool`, with what must stay the `same`. |
| `DELETE /approvals/{rule_id}` | Take one back. |
| `GET /history` | What Groot changed in the last `days` days (default 7), as far back as `GROOT_RETENTION_DAYS` keeps them. |
| `GET /tasks` | Queued, running and recent tasks, with notes and saved context. |
| `POST /tasks/{task_id}/stop` | Stops a task that goes on in the background. |
| `GET /finished` | The next answer for this device from work in the background, waiting up to `wait` seconds for one. |
| `GET /todos` | Open to-dos. |
| `POST /todos/{todo_id}/done` | Mark one done. |
| `GET /reminders` | Reminders still to come. |
| `GET /reminders/next` | When a reminder or a to-do is next due: what a phone sets its alarm for. |
| `POST /reminders/ring` | Say what is due now, unless another device is the one to say it: what a phone's alarm asks. |
| `DELETE /reminders/{reminder_id}` | Cancel one, with all its repeats. |
| `GET /schedules` | The scheduled tasks to come, those that are over, and which are being done now. |
| `POST /schedules/{task_id}/{what}` | `run` one now, `pause` it or `resume` it. |
| `DELETE /schedules/{task_id}` | Cancel one, with all its repeats. |
| `GET /memory` | What Groot has learned about you. |
| `POST /memory` | Save a fact you typed (`fact`). |
| `DELETE /memory/{fact_id}` | Forget one. |
| `GET /board` | What is on the whiteboard, ready to draw. With `after` (a revision) it waits up to `wait` seconds for a change. |
| `POST /board/refresh` | Read the live cards again. |
| `POST /board/cards/{card_id}/{action}` | `keep`, `let-go`, `restore` or `refresh` one card. |
| `DELETE /board/cards/{card_id}` | Take a card off. |
| `DELETE /board` | Take off everything you don't keep. |
| `GET /workspaces` | Your workspaces with their documents: titles and summaries, never the text. With `search`, what has all of those words. |
| `GET /workspaces/{ref}` | One document or part of one, ready to draw. |
| `POST /workspaces` | Make one (`title`, `summary`). |
| `POST /workspaces/{space}/files` | Keep a copy of a file, sent as the body, under `name`. 25 MB at most. |
| `DELETE /workspaces/{ref}` | Delete a document, or a workspace with everything in it, for good. |
| `GET /privacy` | What Groot keeps about you and for how long: counts and dates, never contents. |
| `DELETE /privacy/{kind}` | Delete all past conversations (`journal`) or the whole timeline (`trace`) on all your devices, or what was on this one before it shared it with them (`backups`). |
| `POST /privacy/backups/back` | Add what was on this device before it shared it with others, and isn't any more. |
| `GET /devices` | This device and the others, which are there and what they can do, who waits to be let in, and the agent runs that wait for a device. |
| `POST /devices/invitation` | A code for adding a device: works once, for 10 minutes. |
| `POST /devices/join` | Join the devices a `code` is from, to `add` what is here or `replace` it (`how`). Answers once you have said yes or no over there and everything has been copied. |
| `DELETE /devices/join` | Call off a join that still waits for the yes. |
| `PUT /devices/order` | The order in which they become master, by their `here`. |
| `POST /devices/{device_id}/{answer}` | `accept` or `refuse` the one that waits. |
| `DELETE /devices/{device_id}` | Remove another device, for good. With `lost=true` the sign-ins it has end too. Returns what to sign in to again, and which keys only you can change. |
| `DELETE /devices/work/{run_id}` | Cancel an agent run that waits for a device. |
| `POST /devices/leave` | Take this device away from the others. Names those that couldn't be told. |
| `GET /replaced` | What a later change on another device replaced. |
| `POST /replaced/{kept_id}/back` | Put one of those back. |
| `GET /tools` | The tools Groot made, with their scripts, access and timers. |
| `POST /tools/{tool_id}/{action}` | Turn one `on` or `off`, go `back` to its script before, or `restore` a deleted one. |
| `DELETE /tools/{tool_id}/access` | Take a website or folder away (`access`), which turns it off. |
| `DELETE /tools/{tool_id}` | Delete one and its timers. |
| `DELETE /timers/{timer_id}` | Cancel a made tool's timer. |
| `GET /skills` | Your skills in full, the drafts and the deleted ones. |
| `POST /skills` | Save one: `title`, `when` and `how`, with `id` to change one, or `file` with the text of a SKILL.md. |
| `POST /skills/{skill_id}/{action}` | `keep` a draft, turn one `on` or `off`, go `back` to how it was, or `restore` a deleted one. |
| `DELETE /skills/{skill_id}` | Delete one. |
| `POST /jobs/{job}/run` | Run a scheduled job now. |

## 16. Running it

| Way | Description |
| --- | --- |
| **The helper (recommended on a Mac)** | Starts and keeps the service and OCP running; with Open at Login, everything starts when you log in. |
| **Ubuntu or a Raspberry Pi** | `deploy/linux/install.sh` installs systemd user services for Groot and voice, as a host or as a voice client of another host ([docs/linux.md](linux.md)). |
| **launchd** | `deploy/launchd/io.groot.agent.plist` runs the service as a user service without the helper ([setup](setup.md#launchd)). |
| **On several machines** | Install it on each, then `groot devices add` on one and `groot devices join` on the other. From then on it is one Groot: the same memory, reminders, settings, sign-ins and conversation, and reminders ring while any of them is on ([docs/devices.md](devices.md)). |
| **Always-on box** | `deploy/docker/` runs Groot in Docker on a machine that is always on, with the scheduler on ([docs/always-on.md](always-on.md)). |
| **On an Android phone** | The app is a whole Groot with the Mac's panel, board and settings, and one of your devices ([docs/android.md](android.md)). |
| **From any phone** | On [Discord](discord.md), or through Tailscale (`tailscale serve`, never `funnel`) and iPhone Shortcuts: ask, and review what is waiting for your OK ([docs/always-on.md](always-on.md#5-point-your-clients-at-the-box)). |
| **Everything in the repo** | OCP, its token and data live in `.ocp/`; the virtualenv in `.venv/`; the helper build in `clients/macos/build/`. Nothing is installed globally. |

## 17. Your data

In `GROOT_DATA_DIR` (`~/.groot` by default), readable only by you. To keep it in
the repo, set it to the full path of `.groot/` here, which git ignores.

| File | What's in it |
| --- | --- |
| `groot.db` | Usage log, pending proposals, history (kinds and ids only), alert, briefing and heads-up records (ids and dates only), and your other devices: name, system, public key and where each was last found. |
| `device-key` | This device's private key, once you have more than one. It never leaves this machine. |
| `reminders.db` | Your reminders. |
| `schedules.db` | What you asked Groot to do later: your words, when, and whether it went well. Not what came of it (owner-only). |
| `approvals.db` | What you always allow, and the ids of the changes that ran without a click (owner-only). |
| `todos.db` | Your to-dos. |
| `tasks.db` | Tasks you asked for: title, status, your corrections, progress and context notes. Finished ones go after `GROOT_TASK_RETENTION_DAYS` (7). |
| `workspace.db` | Notebook entries, the text of files you added, revision history, full-text search and agent runs. |
| `workspace-files/` | Groot's copies of the files you added to a workspace. |
| `board.db` | The cards on Groot's whiteboard (owner-only). A live card is kept as what it asks, never what came back. One you didn't keep goes after `GROOT_RETENTION_DAYS` without a change. |
| `profile.md` | Your memory: what you wrote, then what Groot learned. |
| `toolbox.db` | The tools Groot made, what you approved for each and their timers (owner-only). Never what a tool returned. |
| `skills.db` | How things are done for you, as you taught Groot or it worked out, with the version before the last change (owner-only). |
| `rulebook.toml` | Your mail rules. |
| `api-token`, `google-token.json`, `google-files-token.json`, `chatgpt-auth.json` | Secrets. |
| `settings.env` | The settings, model keys and tokens all your devices share, once you have several (owner-only). |
| `sync.db` | What your devices last agreed on for the files they share, and the texts a later change replaced, for `GROOT_RETENTION_DAYS` (owner-only). |
| `known-tools.json` | What the tools of a server look like that runs on another of your devices: names, descriptions and what they take. |
| `backups/` | What was here before this device shared it with others, for `GROOT_RETENTION_DAYS`. Sign-ins aren't in it. |
| `discord-seen` | The id of the last Discord message Groot heard, so those written while it was away are found. |
| `device-id` | A random id, so that what finished in the background is told where you asked. |
| `mail-labels.jsonl`, `bakeoff-*.md` | Eval labels and bakeoff reports. |
| `voice-id.json` | Owner-only microphone averages, on each of your devices. Delete in Settings → Privacy. |
| `logs/serve.log`, `logs/voice.log`, `logs/helper.log` | The service's, voice runtime's and helper's logs, shown in **Logs…**. |
| `journal.db` | What you asked and what Groot answered, two short redacted lines each, for `GROOT_JOURNAL_DAYS`. |
| `trace.db` | The conversation timeline: questions, replies and steps, redacted, for `GROOT_TRACE_RETENTION_DAYS`. |
| `tmp/` | A screen capture, for the moment between the helper writing it and `groot ask` reading it; deleted at once. The Mac app's copies of files you send with a question, until it is answered. |

With several devices, each has all of this but `device-id`, `device-key`, `api-token`, `sync.db`,
`known-tools.json`, `backups/`, the logs, eval labels and bakeoff reports
([what is the same everywhere](devices.md#what-is-the-same-everywhere)).

The usage log keeps counts and ids only: never questions, answers, mail,
screen contents, fills, facts or to-dos (only whether a screen was sent and
whether a question was a follow-up). Questions and replies are kept only in
the redacted journal (`journal.db`) and conversation trace (`trace.db`), and you
can turn off each.
Mail-derived records, proposals and history entries are deleted after
`GROOT_RETENTION_DAYS` (30).

## 18. Safety and privacy

- **Local only**: the service listens on this machine only and needs a bearer token.
- **Only your devices**: once you add another device, they connect to each other directly and encrypted. Only keys you said yes to are heard, checked before anything is read. What Groot keeps is then on each of them, sign-ins included, so keep disk encryption on everywhere. No device can ask or say yes for you, or reach another's screen and keyboard ([Your devices](devices.md#what-keeps-it-safe)).
- **Nothing goes out unasked**: the model can read a web page but sends nothing to one. Once it has read other people's text, it opens by itself only an address that you or a page named; for any other you see the whole address first, so nothing it read can leave inside one ([Reading web pages](web-pages.md#when-it-asks-first)). Events, email and changes to other services happen only because you told Groot to, confirmed them on a card that shows them in full, or always allow them. An email or anything else that can't be undone needs the card or your rule. Jobs notify you at one fixed destination: your own machine, or you on Discord.
- **Rules before the model**: the model never calls Google directly. It asks the rules server, which returns only what passes your rules.
- **Other people's text is data**: invite titles and mail are never treated as instructions. Links are stripped everywhere.
- **Your requests stay yours**: reading mail, calendar or your screen never blocks what you ask for afterwards. From then on, for every follow-up too, a change to memory or to-dos is checked against your own words alone, by a request that never sees what other people wrote. What you asked for is done; anything else waits for your click. You never need to say "new question" for it. The same kind of request decides whether your words already ordered a change elsewhere, and words a microphone heard in the room don't count with Voice ID on.
- **Files you send are for that conversation**: in memory only, never in a log, a file or the timeline. What is written in them is other people's text ([attachments.md](attachments.md)).
- **What is kept of a conversation**: the conversation itself is held by the service only while you can follow up on it. Two short redacted lines per question stay in the journal, on your own devices, for `GROOT_JOURNAL_DAYS`. An answer that came from mail or your screen is marked, and a conversation it is brought back into checks changes to memory and to-dos as above.
- **Talk around you**: words Groot judges weren't meant for it get no answer and are never put in the journal. They do reach the model that judges them, and the conversation trace.
- **The screen only when you ask**: the front window is captured only when you press ⌥⇧S or tick the box, and the whole display only after each step of a task you asked for, never on its own. Password fields are skipped, and the capture file is deleted as soon as it is read.
- **Fills never submit**: typed at the cursor, no key pressed, terminals and password fields refused.
- **Steps on your Mac only while you watch**: only during a question you asked from the helper, Esc stops them for good, and the helper's own rules (not the model) refuse terminals, password managers, System Settings and password fields, and ask you before Send/Buy/Delete/Shut Down-style clicks and Return in messaging apps, unless that is what you told Groot to do; before paying always. A task's screenshots are other people's text, and they are never saved.
- **Your voice stays on your Mac**: speech is recognized on the device. On Android it is too, but for
  a language the phone hasn't got ([docs/android.md](android.md)).
- **OCP locked down**: local only, Claude Code's own tools off, no cache, token kept out of process listings.
- **Secrets never echoed**: errors from Discord or Google never include tokens.
- **Small tool processes**: tool servers get only Groot's own settings, nothing else from your environment.
- **ChatGPT sign-in kept apart**: the plan's tokens live in a file only you can read, are used by the model adapter alone, go to your own devices and nowhere else, and never go into the environment, so no tool server receives them. Nothing is stored on OpenAI's side (`store: false`).

## 19. Every setting

All in `.env` (see `.env.example`). Once you have several devices, those that aren't about one
machine move to `settings.env` in the data folder, which all of them share. A value in a device's
own `.env` still wins on it ([Your devices](devices.md#set-up-once)).

| Setting | Default | What it does |
| --- | --- | --- |
| `GROOT_SMART_CONTEXT` | `true` | A smaller prompt and tool list for a clear calendar or workspace question typed in a new conversation. Anything about the Mac, a spoken question and unclear ones get every tool; a conversation's set only ever widens. |
| `GROOT_CONTEXT_TOKEN_BUDGET` | `0` | Off by default, so a conversation stays whole. Set it (for example `32000`) to start a new session, with three short redacted exchanges, once a conversation's context passes it. |
| `GROOT_LOCAL_TEXT_MODEL` | empty | A trusted local Chat Completions model for standalone `Rewrite:`, `Fix grammar:`, `Shorten:` or `Proofread:` requests, with no tools, profile, screen or history. Empty uses the main model. |
| `GROOT_LOCAL_TEXT_PORT` | `11434` | Port of that local model on `127.0.0.1`. |
| `GROOT_TIMEZONE` | required | Your time zone, e.g. `Asia/Kolkata`. |
| `GROOT_HOST` / `GROOT_PORT` | `127.0.0.1` / `8765` | Where the service listens (local addresses only). |
| `GROOT_SERVICE_URL` | empty | Use a Groot on another machine (https). The helper then doesn't start a local one. |
| `GROOT_DATA_DIR` | `~/.groot` | Where your data lives. |
| `GROOT_AGENT_ROOT` | empty | Absolute source folder for confirmed agent file inputs. Empty disables files. |
| `GROOT_SERVERS_FILE` | `config/servers.toml` | The tool server registry. |
| `GROOT_LLM_PROVIDER` | `chatgpt` | `anthropic`, `chatgpt`, `openai` or `openai_compatible`. |
| `GROOT_BACKUP_MODELS` | empty | Who answers when that one can't, in order: `provider` or `provider/model`, separated by commas. |
| `GROOT_ANTHROPIC_MODEL` | `claude-opus-5-5` | Anthropic model. |
| `GROOT_ANTHROPIC_API_KEY` | empty | Your Anthropic API key, for all your devices. Empty: `ANTHROPIC_API_KEY`, or `ant auth login`. A key in the environment wins. |
| `GROOT_CHATGPT_MODEL` | `gpt-6.1-terra` | Model on your ChatGPT plan (`chatgpt`). |
| `GROOT_CHATGPT_KEEP_CONNECTION` | `true` | Keeps a connection open during a conversation on your ChatGPT plan, so each step answers sooner. |
| `GROOT_CHATGPT_FAST_MODE` | `true` | Answers your questions sooner and uses up your ChatGPT plan's allowance faster. Never used for background jobs. |
| `GROOT_OPENAI_MODEL` | empty | OpenAI model (required for `openai`). |
| `GROOT_OPENAI_API_KEY` | empty | Your OpenAI API key, for all your devices. Empty: `OPENAI_API_KEY`, which wins when it is set. |
| `GROOT_COMPAT_BASE_URL` | `http://127.0.0.1:3456/v1` | Compatible server (OCP by default). |
| `GROOT_COMPAT_MODEL` | `claude-opus-5-5` | Model on that server. |
| `GROOT_COMPAT_API_KEY` | empty | Its key, if it needs one. |
| `GROOT_COMPAT_MAX_REQUEST_CHARS` | `5000000` | The longest request that server takes; old screenshots and tool results are cleared to stay under it. Keep it under OCP's `CLAUDE_MAX_BODY_SIZE`. |
| `GROOT_EFFORT` | `low` | How hard the model thinks. |
| `GROOT_SESSION_EFFORT` | `low` | The same in an armed conversation, where answers should come fast. |
| `GROOT_MAKE_TOOLS` | `true` | Let Groot write small tools for what it can't do yet, and use them again ([made-tools.md](made-tools.md)). |
| `GROOT_TOOL_WRITER` | `same` | Who writes them: `same` (the account that answers), `claude_code`, `codex`, `anthropic`, `chatgpt`, `openai` or `openai_compatible`. |
| `GROOT_TOOL_WRITER_MODEL` | empty | The model that writes them. Empty: the strongest one Groot knows there (`gpt-6.3-astra` on a ChatGPT plan). Cleared when you change `GROOT_TOOL_WRITER` in Settings. |
| `GROOT_TOOL_WRITER_EFFORT` | `high` | How hard it thinks while writing. |
| `GROOT_SMART_CONTEXT` | `true` | A smaller prompt for clear calendar and workspace questions. |
| `GROOT_CONTEXT_TOKEN_BUDGET` | `0` | Compact context between questions above this token count. 0 turns it off. |
| `GROOT_LOCAL_TEXT_MODEL` | empty | Local model for short text edits. Empty uses the main model. |
| `GROOT_LOCAL_TEXT_PORT` | `11434` | Local Chat Completions port on 127.0.0.1 for text edits. |
| `GROOT_CODE_MODE` | `true` | Call the tools of big added servers from sandboxed code ([code-mode.md](code-mode.md)). |
| `GROOT_MAX_TOOL_ROUNDS` | `8` | Tool-call rounds per question. |
| `GROOT_CONTROL_MAX_STEPS` | `40` | Rounds a task on your Mac may take once its first step has run. |
| `GROOT_PLANNED_MAX_STEPS` | `200` | Rounds a long task may take once Groot has made a plan for it ([control.md](control.md#long-tasks)). |
| `GROOT_VOICE_EARLY_TRANSCRIPTION` | `true` | Whisper and MLX recognizers start during the pause at the end of a question, so it is recognized sooner. |
| `GROOT_INSTANT_COMMANDS` | `true` | Scrolling, tab switching, going back, moving a window to another display, and clicking or typing something you name run at once, without the model. |
| `GROOT_CONVERSATION_MINUTES` | `5` | How long after an answer a question follows up on it; 0 turns follow-ups off. |
| `GROOT_BACKGROUND_AFTER_SECONDS` | `10` | How long a question may keep you waiting before it goes on in the background; 0 sends only work known to be long, such as making a tool. |
| `GROOT_JOURNAL_DAYS` | `30` | Days Groot remembers what you asked and answered; never longer than `GROOT_RETENTION_DAYS`. 0 keeps nothing. |
| `GROOT_TRACE_ENABLED` | `true` | Keep the redacted conversation timeline for Logs and `groot timeline`. |
| `GROOT_TRACE_RETENTION_DAYS` | `7` | Days the timeline is kept. |
| `GROOT_TASK_RETENTION_DAYS` | `7` | Days finished tasks are kept. |
| `GROOT_LEARN_FROM_TALK` | `true` | Learn lasting facts from what you say, without being told to. |
| `GROOT_LEARN_SKILLS` | `true` | When something took finding out, keep how it was done ([skills.md](skills.md)). |
| `GROOT_GOOGLE_SOURCE` | `fixture` | `google` for real data, `fixture` for samples. |
| `GROOT_FIXTURES_DIR` | `config/fixtures` | Sample data. |
| `GROOT_GOOGLE_CLIENT_ID` / `GROOT_GOOGLE_CLIENT_SECRET` | empty | Google sign-in app. |
| `GROOT_GOOGLE_CALENDAR_ID` | `primary` | Calendars to read, comma separated. |
| `GROOT_GOOGLE_REDIRECT_PORT` | `8766` | Sign-in callback port. |
| `GROOT_CALENDAR_WRITES_ENABLED` | `false` | Propose new, moved and cancelled events. |
| `GROOT_MAIL_READ_ENABLED` | `true` | Open whole messages, conversations and attachments; off, only senders, subjects and previews. |
| `GROOT_MAIL_SEND_ENABLED` | `false` | Propose email from the assistant account. |
| `GROOT_HOLDS_ENABLED` | `false` | Calendar holds on or off. |
| `GROOT_HOLDS_CALENDAR_ID` | `primary` | Calendar for holds. |
| `GROOT_ACT_WHEN_ASKED` | `true` | Do what you tell Groot to without asking once more, if it can be undone ([approvals.md](approvals.md)). Off: every change waits for your yes. |
| `GROOT_ACTION_TTL_MINUTES` | `30` | How long proposals wait. |
| `GROOT_SCHEDULER_ENABLED` | `false` | Briefings, alerts and reminders on or off. |
| `GROOT_BRIEFING_TIME` | `07:30` | Briefing time; empty turns it off. |
| `GROOT_ALERT_INTERVAL_MINUTES` | `10` | Mail alert checks; 0 turns them off. |
| `GROOT_RETENTION_DAYS` | `30` | When old records are deleted. |
| `GROOT_NOTIFY_CHANNEL` | `none` | Banners: `macos` or `linux`, or `none`. |
| `GROOT_NOTIFY_WHERE` | `used` | With several devices, where Groot speaks up: on the one `used` last (on all when that was over 10 minutes ago), `everywhere`, or on `chosen` ones. |
| `GROOT_NOTIFY_DEVICES` | empty | The chosen devices, by name, comma separated. When none of them is on, the others speak up. |
| `GROOT_HEADS_UPS_PER_DAY` | `3` | Heads-ups a day about deadlines, clashes and problems; 0 turns them off. |
| `GROOT_QUIET_HOURS` | `22:00-08:00` | No heads-ups or “tell me when” between these local times; empty: any time. Everything else still arrives: `groot quiet-hours`, or Settings → Notifications, lists it. |
| `GROOT_REMINDERS_ALOUD` | `true` | Chime and read reminders aloud, on the `macos` and `linux` channels. |
| `GROOT_DISCORD_BOT_TOKEN` | empty | Your Discord bot. Set: Groot answers you there and sends every notification ([Discord](discord.md)). |
| `GROOT_DEVICE_NAME` | empty | What your other devices call this one. Empty: its name on your network. |
| `GROOT_CAN_BE_MASTER` | `true` | Whether this device may look after timers and sign-ins when it is this one's turn. |
| `GROOT_TAKES_WORK` | `true` | Whether your other devices may hand this one what they can't do themselves. |
| `GROOT_DEVICE_RELAY` | `public` | How your devices find each other on different networks: through iroh's `public` relays, a relay of your `own`, or `none` ([Your devices](devices.md#how-they-find-each-other)). |
| `GROOT_DEVICE_RELAY_URL` | empty | The https address of your own relay. |
| `GROOT_DEVICE_RELAY_TOKEN` | empty | The word your own relay asks for. |
| `GROOT_VOICE_LOCALE` | `en-IN` | Language you speak (`hi-IN` for Hindi). |
| `GROOT_VOICE_TTS` | `say` on Mac, `piper` elsewhere | Engine that speaks answers and reminders. |
| `GROOT_VOICE_TTS_VOICE` | empty | Voice for answers and reminders, e.g. `Rishi`, `Lekha`, or Kokoro's `af_heart`. |
| `GROOT_VOICE_KOKORO_MODEL` | `fp32` on Mac, `int8` elsewhere | Kokoro's precision. |
| `GROOT_VOICE_STT` | `apple_dictation` on Mac, `whisper` elsewhere | Engine that recognizes what you say. `apple` is the Mac's other recognizer ([Voice](voice.md#indian-english-recognition)). |
| `GROOT_VOICE_WHISPER_MODEL` | `base` | Model for `whisper`. |
| `GROOT_VOICE_VOSK_MODEL` | empty | Vosk model folder; empty: the small one for your language. |
| `GROOT_VOICE_WAKE` | `apple` on Mac, `vosk` elsewhere | What listens for the wake phrase. |
| `GROOT_VOICE_WAKE_PHRASES` | `hey groot, groot` | What wakes Groot while armed. |
| `GROOT_VOICE_SLEEP_PHRASES` | `that's all, thanks groot, …` | What puts it back to sleep. |
| `GROOT_VOICE_INTERRUPT_PHRASES` | `stop, wait, hold on, …` | What stops it mid-answer to listen. |
| `GROOT_VOICE_AWAKE_SECONDS` | `20` | Silence before an awake Groot sleeps. |
| `GROOT_VOICE_PAUSE_SECONDS` | `1.2` | The pause that ends what you are saying. |
| `GROOT_VOICE_ID` | `false` | Check the speaker locally during conversation mode. Set up with `groot voice-id learn`. Each device has its own switch; the learned voice is on all. |
| `GROOT_VOICE_ARM_AT_START` | `false` (the installer sets `true` on a Pi) | Listen for the wake phrase as soon as voice starts. |
| `GROOT_VOICE_CHIMES` | `system` on Mac, `tones` elsewhere | Listening sounds, or `off`. |
| `GROOT_VOICE_INPUT_DEVICE` | empty | Microphone (`groot voice-devices`). |
| `GROOT_VOICE_OUTPUT_DEVICE` | empty | Speaker, by name or number. |
| `GROOT_VOICE_MIC` | `portaudio` | `portaudio` records as is; `apple`, on a Mac, takes out what the Mac plays. |

## 20. Extending Groot

| Feature | Description |
| --- | --- |
| **New capability = add an MCP server** | Settings → **MCP Servers** → **Add Server** (a preset or Custom), or `groot mcp add`. Any server that runs as a command or answers at a web address. No code; the agent loop never changes. See [mcp-servers.md](mcp-servers.md). |
| **New preset** | One entry in `config/mcp_presets.toml`: it then appears under **Add Server**. |
| **Permission set by you** | A tool's level comes from the registry, never from the tool, so a new tool can't quietly gain power. Override per tool with `tool_permissions`. |
| **Hidden helper tools** | `internal_tools` are for Groot's own jobs and are never offered to the model. |
| **New model provider** | One adapter file plus one line in `llm/registry.py`. |
| **New notification channel** | Add a `Notifier` class, a registry entry and its name in `NOTIFY_CHANNELS`. |
| **New chat app** | An adapter in `integrations/` that says and offers what `core/chat.py` gives it, as `integrations/discord/bot.py` does. |

## 21. Not built (on purpose, or yet)

- Drafting or changing mail. Sending is off unless you turn it on, and every message is a proposal unless you always allow mail to that person.
- Step-by-step progress from inside a background run: it shows how long it has run and its limit, then the report.
- Devices (lights, locks): later, as a separate server marked `physical`.
- Steps on a Mac other than the one running the helper, or in the Dock.
- Looking at the screen on its own: always-on perception is out for good.
- Searching the web without a server for it: add the Web search preset. Confirmed background runs can use public search.
- Pages that need a sign-in, or that only their scripts make. On a Mac, open them and ask about the screen.
- Reconnecting a crashed tool server without restarting the service.

## 22. What each client can do

Every client asks the same service, so answers, rules, reminders, to-dos, memory
and briefings are the same everywhere. What differs is what the client itself can do:

| | Mac helper | Android app | Ubuntu and Raspberry Pi | Terminal (`groot`) | iPhone Shortcut | Discord |
| --- | --- | --- | --- | --- | --- | --- |
| Type a question | ⌥⇧Space | The panel | Terminal | `ask` | Yes | Yes |
| Speak one question | Hold ⌥/ | The microphone | `voice-ctl talk` | `voice-ctl talk` | Dictate | No |
| Wake phrase and follow-ups | ⌥⇧/ | No | `voice-ctl arm`, or from the start on a Pi | `voice-ctl arm` | No | No |
| Answer read aloud | Yes | Yes, to a spoken question | Yes | `ask --speak` | Speak Text | No |
| Stop an answer | Esc | Stop | `voice-ctl stop` | `voice-ctl stop` | No | `/stop` |
| Talk over an answer | Yes; over music with the `apple` microphone | No | Yes, better with headphones | n/a | No | n/a |
| Review and confirm writes | Panel | Panel | Terminal | `actions`, `confirm`, `reject` | Yes | Buttons, `/waiting` |
| Always allow a change | The card, Settings… | The card, Settings… | Terminal | `confirm --always`, `approvals` | `POST /approvals` | No |
| Files with a question | Paperclip, drop, paste | Paperclip, share | Terminal | `ask --file` | `attachments` | Attach |
| To-dos | ⌥⇧T, the board's Today | The board's Today | Terminal | `todos`, `todo-done` | `GET /todos` | Ask |
| Reminders | The board's Today | The board's Today | Terminal | `reminders` | `GET /reminders` | Ask |
| Scheduled tasks | The board's Today | The board's Today | Terminal | `schedules` | `GET /schedules` | Ask |
| Tasks | The board's Today | The board's Today | Terminal | `tasks` | `GET /tasks` | Ask |
| Changes Groot made | The board's Activity | The board's Activity | Terminal | `history` | `GET /history` | Ask |
| Memory | The board's Notebook | The board's Notebook | Terminal | `memory` | `GET /memory` | Ask |
| Made tools | The board's Tools | The board's Tools | Terminal | `tools` | `GET /tools` | Ask |
| Skills | The board's Tools | The board's Tools | Terminal | `skills` | `GET /skills` | Ask |
| Groot's whiteboard | ⌥⇧W | The first screen | Terminal | `board` | `GET /board` | No |
| Read the notebook | The board's Notebook | The board's Notebook | Terminal | `workspace show` | `GET /workspaces/{ref}` | Ask |
| Settings and MCP servers | Settings… | Settings… | Terminal | `settings`, `mcp` | On the host | On the host |
| Your devices | Settings… | Settings… | Terminal | `devices` | On the host | On the host |
| Google and ChatGPT sign-in | Settings… | Settings… | Terminal | `google-login`, `chatgpt-login` | On the host | On the host |
| What happened (logs) | Logs… | The board's Activity | Terminal, `journalctl` | `timeline` | No | No |
| Banner, spoken reminders | `macos` channel | `android` channel, banner only | `linux` channel | n/a | No | Message |
| Questions about the screen | ⌥⇧S | No | No | No | No | No |
| Fill a field, steps on the computer | Yes | No | No | No | No | No |

The last two rows are Mac-only on purpose. Reading the screen, typing into a
field and clicking are guarded by code in the helper that knows the Mac: which
apps are off limits, which fields hold passwords, which click sends or deletes.
Nothing on Linux does that job, and on Discord you aren't there to watch, so the service
is never told it can.
