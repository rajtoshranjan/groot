# Scheduled tasks: Groot does it later

A [reminder](features.md#5-reminders-and-to-dos) tells you something. A scheduled task is work: at
its time Groot looks things up, judges, writes and acts, then tells you how it went.

> **You:** Every weekday at 8, look at what came in overnight and tell me only what needs me today.
> **Groot:** Every weekday at 08:00, from Monday.

> **You:** On Friday at 4, collect what I finished this week and put it in the Updates doc.

## Which one does what

| You want | Say | It is |
| --- | --- | --- |
| To be told something at a time | "Remind me to call the bank at 5" | A reminder |
| Groot to look, judge or do something at a time | "At 5, check whether Sam answered and if not, tell me" | A scheduled task |
| A number or a page looked at again and again | "Tell me when the rate passes 90" | A [made tool](made-tools.md#on-a-timer) on a timer: no model, so it costs nothing |

## What you can set

- **When**: once, every day, on weekdays, on days you name, or every so many minutes or hours (15
  minutes at least), perhaps only between two hours of the day, perhaps until a date.
- **When to say nothing**: "only tell me if something is wrong". Otherwise you always hear.
- **To change one**, say so: "make that 9 o'clock". "What have you scheduled?" lists them.

## What it may do

Everything a question may, with the same checks. What your words ordered when you scheduled it runs
([how Groot knows](approvals.md#how-it-knows-that-you-told-it-to)), and so does what you
[always allow](approvals.md#what-you-always-allow). Any other change waits for you as a card, for a
day instead of half an hour, and the message says so. With [Voice ID](voice.md#voice-id) on, so does
every change of a task that the open microphone heard.

Nobody is at the Mac then, so it never clicks or types there. It can't schedule more tasks, only
cancel itself once there is nothing left to do.

## Where you see them

**Today** on [Groot's board](board.md) lists them under **Scheduled**, with when each is next and how
it went last. Do one now, pause it, have it go on, or cancel it, with a few seconds to undo. What one
did is in **Activity**, and you can ask about it: "what did you find this morning?"

```
groot schedules                 # all of them, with ids
groot schedules run 1a2b3c4d    # now, whenever it is due
groot schedules pause 1a2b3c4d  # and resume
groot schedules cancel 1a2b3c4d
```

## When things go wrong

| What happened | What Groot does |
| --- | --- |
| The computer slept through it | Does it once when it wakes, not once for each time missed. More than an hour late, it knows and takes that into account |
| It failed before it changed anything | Tries again 10 minutes later, three tries in all, then tells you why |
| It failed after it had changed something, or ran out of steps | Tells you, and doesn't try again: nothing is done twice |
| Three times in a row couldn't be done | Pauses it and tells you. **Resume it** starts it again |
| Groot was closed in the middle | The next start tells you that it was cut off |
| It is due in your quiet hours | One that repeats within the day waits until they end. One set for a time of its own is done then |

## What it needs

`GROOT_SCHEDULER_ENABLED`, and somewhere to tell you: a banner, [Discord](discord.md) or another of
[your devices](devices.md). Without them Groot says so when you ask for one.

With several devices, the one that looks after timers does them. A phone sleeps too often for that:
on its own it can show them, cancel them and do one when you press **Do it now**, but not by itself
at their time.

Each time is a question to your model, and counts toward your plan or key like one. At most 30
tasks, each 1,500 characters, starting within a year.

## How it works

1. `schedule_task` in `servers/schedules/` keeps the title, your words and the times in `schedules.db`,
   readable only by you. After Groot has read other people's text, one you didn't ask for is a card.
2. Every minute `core/jobs/scheduled.py` asks what is due and starts at most two at once. Each is moved
   to its next time before it starts, so a crash never does one twice.
3. It goes through `handle` as an event of its own (`ScheduledTask`), in a new conversation that is in
   the background from the start. The words you scheduled it with are the only ones that count as yours.
4. The answer is sent without links, as any notification. An answer of `[nothing to tell]` is not sent.
5. What is over is deleted after `GROOT_RETENTION_DAYS`.
