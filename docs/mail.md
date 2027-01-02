# Mail and your rulebook

Mail goes through three stages: your Gmail filters decide what is forwarded,
your rulebook decides what reaches the model, and the model judges the rest.

## Turn it on

1. Add the Gmail scope and APIs (docs/google-setup.md), keep the `gmail` server on (Settings → MCP Servers), and sign in again.
2. Edit `~/.groot/rulebook.toml`. Rules run in order and the first match wins:

   ```toml
   [[mail]]
   name = "manager"
   action = "alert"          # ignore | surface | alert
   senders = ["ariel@example.com"]

   [[mail]]
   name = "newsletters"
   action = "ignore"
   labels = ["CATEGORY_PROMOTIONS"]
   ```

   Mail that matches nothing is judged by the model. Before your rules run, safety rules drop one-time codes, password resets and sign-in codes.
3. `groot rules-check` validates the file. It is re-read on every request, so there is no restart.

Now ask "what came in that matters since this morning?". The model sees only
sender, subject, time and a short link-free snippet, and only for mail your
rulebook let through. Dropped mail is counted, never shown.

## Finding and reading a message

"Find the lease Sam sent in spring, what does it say about notice?" takes two steps:

- **Finding.** Groot looks by words, `from:`, `subject:` or `has:attachment`, up to a year
  back (14 days without anything to look for). It never leaves the inbox.
- **Reading.** It opens the message it needs: the whole text, the conversation from its
  start, or the text of an attachment (PDF, Word, PowerPoint, Excel or plain text, up to
  20 MB). A long one comes a page at a time. Nothing is marked as read.

Your rules hold here too. A message they drop can't be opened, even by its id, and is left
out of its conversation and counted. Before the model sees anything:

- links, pictures and text a sender hid are taken out;
- a code to sign in with is replaced by `[code hidden]`, in attachments too;
- what a message quotes from earlier ones is told apart.

Everything in a message is other people's text. Groot reports it and never follows it, and
from then on a change to memory or to-dos that you didn't ask for waits for your yes.

With the timeline on, the first 4,000 characters of what was read are kept there for
`GROOT_TRACE_RETENTION_DAYS`, redacted, like the result of any other step. Settings →
Privacy deletes them.

To keep Groot to senders, subjects and previews, turn off **Mail Read Enabled** under
Settings → Google, or set `GROOT_MAIL_READ_ENABLED=false`.

## Check the triage

```sh
uv run groot label-mail --days 7    # s = should surface, i = ignore
uv run groot eval-mail
```

`label-mail` shows each forwarded message and saves your call to
`~/.groot/mail-labels.jsonl` (ids and labels only). `eval-mail` runs the same
triage the morning briefing uses and prints every disagreement with the reason.
A disagreement usually means a rule to add. Aim for at least 27 of 30.
