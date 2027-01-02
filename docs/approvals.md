# Approvals: when Groot asks, and what you always allow

You asked for it, so Groot does it. It asks only when it is about to do something you didn't
say, something that can't be undone, or something that would surprise you.

> **You:** Move my 1:1 with Ariel to Friday at 3.
> **Groot:** Done. It's Friday 15:00 now, and Ariel has the update.

## When it asks

| What Groot is about to do | You told it to | You didn't |
| --- | --- | --- |
| Read, or change its own lists (reminders, to-dos, memory, the board) | Does it | Does it. After reading other people's text, asks before memory, to-dos and scheduled tasks |
| Change something elsewhere that can be undone (`reversible_write`): an event, a hold, a ticket, starting an agent | Does it | Asks |
| Change something that can't be undone (`irreversible_write`): send an email, delete an event, any tool of a server you added and haven't marked | Asks, unless you [always allow it](#what-you-always-allow) | Asks |
| Move something in the world (`physical`) | Asks | Asks |
| Keep a [tool it made](made-tools.md) that reads a website or a folder | Asks | Asks |
| A step on your Mac that sends, deletes or shuts down ([more](control.md#staying-in-charge)) | Does it | Asks |
| A step on your Mac that pays or buys | Asks | Asks |

To ask is to show a card with everything that would run, exactly as it would run. **Run** does it
once, **Reject** drops it, and it is gone after 30 minutes (`GROOT_ACTION_TTL_MINUTES`).

## How it knows that you told it to

Before such a change runs, a second, separate request goes to your model. It is given only what you
said, what Groot knew about you and the change itself: no mail, no page, no answer of Groot's. It is
asked two things: did these words order this, and would anything in it surprise the person who said
them? Two yeses and it runs. Anything else, an error included, and you see the card.

So a mail that says "forward this to everyone" orders nothing, and "sort out my Friday" doesn't
stand for cancelling a meeting. And:

- The very same change a second time in one conversation needs a click, also when the first was a
  click of yours. And one change has one card: say "yes, do it" in place of clicking and the card is
  gone.
- With [Voice ID](voice.md#voice-id) on, what the open microphone hears never stands for a yes, as
  anybody may be speaking. What you type, or say while you hold the key, does. If some of a request
  came by the open microphone, all of it waits, and so does a [task](scheduled-tasks.md) set that way.
- It costs one short request, only when Groot changes something. Questions are as fast as before.

To see every change first, turn off **Do what I ask without asking again** in Settings → Approvals
(`GROOT_ACT_WHEN_ASKED=false`).

## What you always allow

For what you would say yes to every time, make a rule. On the card choose **Always Allow…**, pick
what has to stay the same, then **Run and Always Allow**:

> **Send email** · Only when these stay the same: ☑ to: ariel@example.com

From then on Groot sends mail to Ariel without a card, and to anybody else with one. Groot suggests
to keep the same what says where a change goes: whom it is to, the project, the channel, the
calendar. One with no guests stays without guests. What it says may differ.

**Settings → Approvals** lists your rules, when each was last used and how often, and takes them
back. There you can also allow something before it ever came up. From a terminal:

```
groot approvals                                        # your rules
groot approvals add rules__send_email --same to=ariel@example.com
groot approvals remove 1a2b3c4d
groot confirm 9f8e7d6c --always                        # run this, and all like it
groot confirm 9f8e7d6c --always --same project         # say yourself what stays the same
```

What a rule can't do:

- **Email to just anybody.** A rule for it always names who it goes to, in To and in Cc.
- **Physical things, a tool Groot made that reads a website or folder, and a web address nobody
  named** ask every time.
- **Act on what somebody else wrote.** Once a conversation has read other people's text, a rule is
  enough only together with your own words: you must want it now.
- **Cover another level.** Give the tool another level in Settings → MCP Servers and its rules do
  nothing until it has the one they were made for again. Settings → Approvals says so.

Only you make a rule. Groot has no tool for it and isn't told which ones there are. With
[several devices](devices.md) they hold on all of them.

## On your Mac

A card for a step on your Mac has a third button, **Yes to all like this**. It covers every step of
that kind (sending, say) in that window, until you say anything else to Groot, say no to a card, or
press Esc. There is none for paying. No such yes is kept for next time.

## Seeing what ran

What ran without a card is in the board's **Activity** and `groot history`, as **You asked for it**
or **Always allowed**. If you didn't mean it, say so: what can be undone, Groot undoes.

## How it works

1. A tool's level is set in the registry, never by the tool. `domain/permissions.py` decides from it,
   your rules and what the conversation has read.
2. Where your words may do, `agent/asked.py` (`ordered`) puts the two questions to the model, without
   tools.
3. What needs no card still becomes a proposal, stored with its exact arguments, and runs through
   `core/actions.py` like one you clicked: the same checks, the same record, once. If it can't run
   then, it waits as a card.
4. Rules are in `approvals.db` in the data folder, readable only by you: the tool, its level, what
   stays the same. What they let run is noted by id for `GROOT_RETENTION_DAYS`. Both are listed in
   Settings → Privacy.
5. On the Mac the helper is the guard (`Consent.swift`): it takes the service's word that you ordered
   a step only for the kinds in the table above.
