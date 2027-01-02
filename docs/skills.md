# Skills: how things are done for you

Memory holds facts about you. A skill holds how something is done: the steps of your weekly
report, the format you like, the one setting that made an upload work. Groot reads it before it
does the thing again, so it asks you less and doesn't make the same mistake twice.

> **You:** From now on, start my weekly report with the numbers, then the risks, and never mail it.
> **Groot:** Saved. That's how I'll do the weekly report.

The next time you say "write the weekly report", in any conversation and on any of
[your devices](devices.md), it goes by that.

## Where they come from

| From | How | When Groot goes by it |
| --- | --- | --- |
| **You, in a conversation** | "From now on…", "always do it like this", "remember how we did that" | At once |
| **You, in writing** | The **+** beside Skills on the board's Tools page, or `groot skills add notes.md` | At once |
| **Groot itself** | A task took finding out: a step failed before one worked, you said it should go differently, or it took many steps. Once you have been quiet for a minute, Groot works out what is worth keeping, which is mostly nothing | At once, or after your yes: see below |

What Groot works out waits for you as a **draft** when:

- it had read other people's text on the way: mail, a page, your screen, a server you added.
  Something written there could have asked for it;
- it would change a skill you wrote yourself.

A draft does nothing until you press **Keep**. The next answer tells you that there is one.

`GROOT_LEARN_SKILLS=false`, or **Learn skills** in Settings → Privacy, stops Groot from working
skills out by itself. What you teach it is still kept. Learning runs on the timer, so it needs
`GROOT_SCHEDULER_ENABLED`.

## Seeing and changing them

**Tools** on [Groot's board](board.md) (⌥⇧W on a Mac) lists them under the tools, and the drafts
above everything else. Open one to read it, change it, turn it off, go back to how it was before
the last change, or delete it. Deleting has an **Undo**.

```
groot skills                            # all of them, with drafts and deleted ones
groot skills show "weekly report"       # as a SKILL.md
groot skills add weekly-report.md       # from a file, or from stdin
groot skills keep 1a2b3c4d              # keep a draft
groot skills off "weekly report"        # and on
groot skills back "weekly report"       # how it was before the last change
groot skills delete "weekly report"     # restore brings it back
```

A file is a `SKILL.md`, as other assistants use them: a `name` and a `description` at the top
between `---` lines, then the text. Notes under a heading work as well.

You can also say it: "how do you do my weekly report?", "forget how to book trains".

## What a skill can't do

A skill is text. It gives Groot no tool, no access and no permission it didn't have: whatever it
says, each step goes through the same checks, and what needed your yes still needs it. It isn't
run, so there is nothing in it to run. For something that computes or reads a website, Groot
makes a [tool](made-tools.md).

A skill that holds a password, a key or a code is refused, whoever wrote it.

## What it costs

Groot sees only each skill's title and when to use it, in at most 4,000 characters, and reads the
rest of one when it needs it. When your question plainly names a skill, it is read before the model is
asked, so that takes no extra round. With no skills, one short paragraph is added to the instructions.

Working one out is a single short request to your model after the conversation, at most 12 a day.
No answer waits for it.

## Limits

200 skills, 10 drafts, 12,000 characters each. A title is at most 80 characters, and when to use it 240.
Past that many drafts nothing more is worked out until you have looked at them. What you deleted is kept for
`GROOT_RETENTION_DAYS`, and so is a draft you never answered. Groot doesn't work out again what you deleted
or turned off.

## How it works

1. `servers/skills/` keeps them in `skills.db`. The model has three tools: `read_skill`, `save_skill` and
   `forget_skill`. Keeping a draft, turning one on, going back and restoring are your clicks, so they are
   internal tools.
2. `agent/skills.py` writes the list for the instructions. It is the same for every conversation until
   a skill changes, so the prompt cache holds.
3. After other people's text, `save_skill` and `forget_skill` become proposals: the server is
   `confirm_after_untrusted`.
4. After an answer the loop's steps (names, arguments, whether they failed, a short piece of each result) go to
   `core/jobs/skills.py`, redacted and in memory only. If the task may have taught anything, one request
   with no tools says what to keep, as data. `domain/skills.py` checks it like anything a model writes.
5. Each device works out what was done on it. The skills themselves are the same on all your devices.
   When two change the same skill at once, the later change stays and the other is under
   **Changes → Replaced**.

## What is kept

`skills.db` in the data folder, readable only by you: the skills, the version before the last change, and how
often and when each was used. It is listed in Settings → Privacy. The logs name a skill by its id.
