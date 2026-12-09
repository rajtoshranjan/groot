# Phase 2: mail with your rulebook

Mail goes through three stages: your Gmail filters decide what is forwarded,
your rulebook decides what reaches the model, and the model judges the rest.

## Turn it on

1. Add the Gmail scope and APIs (docs/google-setup.md), keep `GROOT_MAIL_ENABLED=true`, and run `groot google-login` again.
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

## The done test: 27 of 30

```sh
uv run groot label-mail --days 7    # s = should surface, i = ignore
uv run groot eval-mail
```

`label-mail` shows each forwarded message and saves your call to
`~/.groot/mail-labels.jsonl` (ids and labels only). `eval-mail` runs the same
triage the morning briefing uses and prints every disagreement with the reason.
A disagreement usually means a rule to add. Done is at least 27 of 30.

## Then Gate 2

For the next three weeks, `groot stats` shows self-started uses and "only here"
flags per week and says whether Gate 2 passed: 4+ uses and 1+ "only here" a
week, three weeks running. Fewer than 2 uses a week for two weeks means stop or
rethink.
