# Mail and your rulebook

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

## Check the triage

```sh
uv run groot label-mail --days 7    # s = should surface, i = ignore
uv run groot eval-mail
```

`label-mail` shows each forwarded message and saves your call to
`~/.groot/mail-labels.jsonl` (ids and labels only). `eval-mail` runs the same
triage the morning briefing uses and prints every disagreement with the reason.
A disagreement usually means a rule to add. Aim for at least 27 of 30.
