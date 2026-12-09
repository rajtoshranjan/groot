# Personal AI Assistant — Final Scope

Dec 8, 2026 · @Rajtosh Ranjan

## Changes from the brainstorm

The brainstorm's architecture holds up. Six changes fix what it got wrong or left open, starting with a test week before any code. Each one is argued in Decision review.

- **A shadow week comes first.** Seven days with the assistant you already have decides go or no-go and produces the first mail rules. It replaces "try OpenClaw for an evening".
- **Google access goes through Google's own MCP servers.** [Google's rules of 24 Nov 2026](https://workspaceupdates.googleblog.com/2026/11/mcp-servers-cli-standardized-usage-tiers-now-available.html?hl=en_IR) require AI agents to reach Gmail and Calendar this way, enforced from 1 Feb 2027. Third-party servers and direct REST calls are out.
- **Hermes is dropped.** It is a full personal agent in the same risk class as OpenClaw, not a thin runtime.
- **Mail is forwarded through filters.** OTPs, password resets and finance mail never reach the assistant's account.
- **Memory gets a design and a phase.** It holds only facts you wrote and approved; anything derived from mail or calendar expires within 30 days.
- **Use is measured from day one.** Every request is logged, and a usage gate after Phase 2 decides whether to continue.

## Purpose and motive

The assistant answers questions about your calendar and mail using rules and context you own, and later acts on them with your approval. Version 1 serves one person, reads one Google account, runs on one laptop and is reached by a hotkey.

It earns its place only where it beats tools you can already use. [Claude's connectors](https://claude.com/docs/connectors/google/calendar) read Gmail and Calendar, [ChatGPT Pulse](https://openai.com/index/introducing-chatgpt-pulse/) writes a morning briefing from both, and Google's [CC](https://blog.google/technology/google-labs/cc-ai-agent/) emails one daily. Some of these are limited by plan or country, which Phase 0 checks.

**Motive: utility first.** Success means doing a job nothing else does, measured by the gates below. If Phase 0 finds no such job, the project continues only as a declared learning project, judged on what you learned rather than on use.

## Differentiators

The build is justified only by four things the tools above don't give you. Each phase must deliver at least one of them or be a cheap enabler.

- **D1 · Your rulebook, in code.** Rules you write about senders, topics and thresholds decide what reaches you. They are testable and stay fixed, unlike a preference typed into a chat.
- **D2 · Memory you own.** A plain file of facts you wrote, readable, editable and versioned. Nothing enters it without your approval.
- **D3 · Systems no vendor joins up.** Named from the Phase 0 log. Gmail plus Calendar alone is Google's home ground, not a differentiator.
- **D4 · Interruptions on your terms.** The assistant reaches out only when one of your rules fires, on the channel you pick. Vendor briefings run on the vendor's schedule and judgment.

Phase 1's plumbing and Phase 3's voice input are the cheap enablers, a weekend each. Any other phase that adds none of D1–D4 is not progress on the product.

## Architecture

One local service sits between a hotkey and Google. Your rules decide what the model sees, and answers come back as plain text.

&#91;embedded content: architecture · 8 parts, data flows upward\]

Read it bottom to top: mail is filtered by Gmail and then by your rulebook before the agent loop and model see it.

| Area | Decision |
| --- | --- |
| Service | One local HTTP service, bound to 127.0.0.1 and protected by a bearer token. Its entry point is `handle(event)`: a user message is one event type, and Phase 4 adds a timer. |
| Agent loop | Hand-written, roughly 150–300 lines, or a thin vendor SDK with an MCP client. No LangChain, LangGraph, OpenClaw or Hermes. |
| Model | One cloud provider, Claude or GPT, chosen in Phase 1 by running your own 10 questions on both. Prompt caching on, and a monthly spend cap set in the provider console. |
| Google access | Google's official [Gmail and Calendar MCP servers](https://developers.google.com/workspace/guides/configure-mcp-servers?hl=en), or the Workspace CLI, with read-only scopes. A new OAuth client marked "Use this client for an AI-powered agent", in an app published "In production". |
| Rules layer | The model never calls Google tools directly. It calls your tools, such as `schedule(range)` and `mail_digest(since)`, which query Google, apply the rulebook and return only what passes. |
| Mail pipeline | Three stages in a row: Gmail filters decide what is forwarded, the rulebook decides what reaches the model, and the model judges and summarises. |
| Memory | `profile.md`, written by you and loaded into the system prompt. The assistant may propose additions drawn from your own messages; you approve each one. |
| Storage | SQLite for the request log, token counts, latency, rule hits and feedback flags. No mail bodies are stored, and mail-derived rows are deleted after 30 days. |
| Client | The hotkey tool native to your OS: Raycast or Hammerspoon on macOS, AutoHotkey on Windows, sxhkd on Linux. Answers show as plain text; voice later comes from an existing dictation app. |
| Hosting | The laptop, as an auto-started user service with disk encryption on. An always-on box arrives only in Phase 4. |

## Built to grow

Calendar and mail are the first capabilities, not the destination. Growth adds servers and event types; the loop, the memory and the security model stay the same.

- **Every capability is an MCP server.** Your rules layer is the first; notes, home devices and any later system join the same way. The agent loop speaks only MCP, so adding a system means registering a server, not editing the loop.
- **Every trigger is an event.** Hotkey, timer, phone message, webhook or sensor all enter through `handle(event)`. Clients stay thin and hold no logic.
- **Every tool carries a permission level,** set when its server is registered. The loop enforces the level, so a new tool can't quietly gain power.

| Level | Examples | Allowed when |
| --- | --- | --- |
| Read | Calendar, mail, notes, device status | Always |
| Reversible write | Holds on the assistant's calendar, drafts, notes | You confirm each action |
| Irreversible write | Sending mail, deleting, paying | You confirm the exact action, shown in full |
| Physical | Locks, lights, appliances | Only in a run that never read mail; you confirm anything safety-related |

A run that has read untrusted content may propose a write but never runs one unconfirmed. Likely order after Phase 5: the systems your Phase 0 log names, a phone channel, home devices, then voice in the room. Each new system must pass the Phase 2 test: a job no vendor does for you.

## Security model

The assistant reads untrusted email, so no run may combine private data, untrusted content and a way to send data out. Simon Willison calls that mix the [lethal trifecta](https://simonwillison.net/2025/Jun/16/the-lethal-trifecta/); Phases 1–3 break it by giving the agent no outbound channel, and Phase 4 adds one narrow path.

| Risk | Control | From |
| --- | --- | --- |
| An email tells the agent to leak data | No outbound tool: no web fetch, no send, no webhooks. The client renders plain text, so no image loads and no link opens by itself. Phase 4 briefings go to one fixed recipient as plain text, with link previews off. | Phase 1 |
| A leaked token exposes years of mail | The agent signs in only to a dedicated Google account with 2FA on. Gmail filters forward only matching new mail, never OTPs, password resets, bank, ID or medical mail. | Phase 0 |
| The integration reaches more than it needs | Read-only scopes such as `gmail.readonly` and `calendar.events.readonly`; never `gmail.modify`, `gmail.compose` or `calendar.events`. Google-hosted servers, no third-party integration code. | Phase 1 |
| An email plants a false memory | Memory changes come only from your own messages, and you approve each one. Nothing read from mail is ever written to memory. | Phase 1 |
| The OAuth grant dies every 7 days | Publish the app "In production" and click through Google's unverified-app warning once. In Testing status, [grants expire after 7 days](https://support.google.com/cloud/answer/15549945?authuser=7). | Phase 1 |
| The local service is reachable from the network | Bind to 127.0.0.1, require a bearer token, never port-forward. Remote access only through Tailscale, from Phase 4. | Phase 1 |
| Logs become a second mailbox | Log message IDs, rule hits and token counts, never bodies. Delete mail-derived data after 30 days, matching Google's cap for agents. | Phase 1 |
| A write tool does something wrong | Every write needs your confirmation. Calendar holds go to an assistant-owned calendar first; mail stays draft-only. | Phase 5 |
| An email triggers a device action | Device tools never run in a turn that has read mail. | After Phase 5 |

**Kill switch.** Delete the forwarding filters, remove the calendar share, revoke the app at myaccount.google.com/permissions and delete the model API key. Put these four steps in the README on day one.

## Roadmap

Six phases, each with a definition of done, and three gates that can stop the project before it costs more.

&#91;embedded content: roadmap · 6 phases, 3 gates\]

Each gate can stop the project before the next spend; Gate 2 is the real test, after three weeks of real mail use.

| Phase | Builds | Done when |
| --- | --- | --- |
| 0 · Shadow week, 7 days | Dedicated account, filtered forwarding and calendar share. Connect that account to an assistant you already use, and log every question, miss and wished-for rule. | You have 5–10 ranked jobs, a first rulebook of 10 rules and a go or no-go. |
| 1 · Calendar plumbing, a weekend | Hotkey → service → Calendar MCP → answer, plus `profile.md`, the request log and the spend cap. Every request carries the current date, time and time zone. | "Tomorrow", "am I free Thursday 3–5" and "next meeting with X" are answered correctly, including just after midnight IST. Every request is logged with tokens and latency. |
| 2 · Mail with your rulebook, 2–3 weeks | Gmail MCP read tools behind the rules layer, answering "what came in that matters since X?" | On 30 real emails you labelled, its surface-or-ignore calls match yours at least 27 times. No raw inbox dump ever reaches the model. |
| 3 · Voice input, a weekend | An existing dictation app bound to the hotkey; no custom speech-to-text. | Your 10 test questions work spoken, and you choose voice for some of them in daily use. |
| 4 · Proactive briefing | An always-on box at home, a timer as a second event source, and a morning briefing plus rule-triggered alerts on a channel you pick. Tailscale for phone access. | 14 daily briefings in a row arrive with no manual fixes, each with at least one item your rulebook surfaced. |
| 5 · Earned writes | Holds on an assistant-owned calendar shared with you. Mail drafts only after deciding on real-account access. Every write confirmed. | Two weeks of writes with no unwanted change. |

Targets are starting points; tune them after the first week of each phase.

## Changes, Dec 9 2026

The user changed five rules to get everyday conveniences
(`docs/superpowers/specs/2026-12-09-assistant-features-design.md`):

- **Memory saves itself.** Facts the user states are saved straight away and
  named in the answer ("Noted: …"); "forget that" undoes one. Still refused in
  any conversation that read mail, calendar or the screen.
- **To-dos come from what the user says**, without asking, under the same rule.
- **The screen, only when asked.** A hotkey sends the front window's text and a
  screenshot with the question. Groot never looks on its own; always-on
  perception stays out for good. Screen content is treated like mail.
- **Filling a field.** Groot may type an answer into the field the user had
  focused, without asking. It never submits or presses a key, and refuses
  terminals and password fields.
- **The helper holds Accessibility and Screen Recording**, for those two only.

## Out of scope

Four items are out for good; the rest wait for a named trigger.

| Item | Status | Revisit when |
| --- | --- | --- |
| Autonomous R&D or self-directed design work | Out for good | Never |
| Always-on perception or surveillance | Out for good | Never |
| Sending email without per-message approval | Out for good | Never |
| OpenClaw, Hermes or any skill-marketplace agent holding real credentials | Out for good | Never; a throwaway sandbox for curiosity is fine |
| Room speaker and wake word | Not now | Phase 4, if a spoken briefing beats a phone notification |
| Real-account mail access | Not now | "What's waiting on me?" tops the Phase 0 log, or Phase 5 needs drafts |
| Device and home control | Not now | After Phase 5, in a separate agent run that never reads mail |
| Vector database or RAG | Not now | Memory outgrows the system prompt |
| LangGraph or multi-agent frameworks | Not now | A workflow needs branching you can't write plainly |
| Docker | Not now | The move to the always-on box |
| A local model | Not now | A local model matches the cloud one on your Phase 1 questions |

## Success and stop tests

The project continues past Phase 2 only if logged use shows it does a job nothing else does.

- **Logged from Phase 1.** Every request is stored with time, client, tools called, tokens and latency.
- **"Only here" flag.** One keystroke after an answer marks it as something your existing assistant couldn't have given.
- **Continue (Gate 2).** Over the 3 weeks after Phase 2 ships: at least 4 self-started uses a week, and at least 1 "only here" answer a week.
- **Stop or rethink.** Fewer than 2 uses a week for 2 weeks running, or you catch yourself asking the old assistant the same questions.
- **Learning track.** If you choose learning as the motive, a phase passes when it ships with one page of notes on what you learned. Pick the track before Phase 1, not after the numbers come in.

## Open questions

Nine questions remain open. Each has a default, so none blocks Phase 0.

| Question | Decide by | Default if undecided |
| --- | --- | --- |
| What goes into rulebook v1? | End of Phase 0 | The ten rules your shadow-week log asks for most often. |
| Real-account mail access? | End of Phase 0 | Stay on the dedicated account. |
| Do Google's official MCP servers accept your account type? | Phase 1, first evening | Try the Workspace CLI next, and read Google's AI Tools Addendum before considering any other path. |
| Claude or GPT? | Phase 1 | Run your 10 calendar questions on both and keep the better one. |
| Which hotkey tool? | Phase 1 | The one native to your laptop's OS. |
| Speech-to-text if you speak Hindi or mix it in | Phase 3 | Whatever your dictation app supports; Parakeet covers only English and European languages. |
| Briefing channel: speaker or phone? | Phase 4 | A phone notification; a speaker only if you would really listen at 8 am. |
| Remote access: Tailscale or a cloud VM? | Phase 4 | Tailscale to a box at home; a sleeping laptop is unreachable either way. |
| Name | Any time | A codename; naming is off the critical path. |
