# Phase 5: earned writes (calendar holds)

Groot can now block time, but only on a calendar the assistant account owns
and has shared with you, and only after you confirm each hold. Your real
calendar stays shared read-only, so it can't be written to at all.

## Turn it on

1. In the assistant account's Google Calendar, share its calendar (or a new one called "Groot holds") with your real account so the holds show up next to your events.
2. Add the `calendar.events` scope to the OAuth app (docs/google-setup.md).
3. In `.env`: `GROOT_HOLDS_ENABLED=true`, and `GROOT_HOLDS_CALENDAR_ID=primary` (or the "Groot holds" calendar id).
4. `groot google-login` again, then restart the service.

## How a write works

```
$ groot ask "block 10 to 11 tomorrow for the budget"
I've proposed a hold for tomorrow 10:00–11:00. It runs once you confirm.

Proposed action 3f9a1c2e: rules__create_hold (reversible_write)
  end: 2026-12-10T11:00:00
  start: 2026-12-10T10:00:00
  title: Budget

Nothing has run. `groot confirm <id>` runs it, `groot reject <id>` drops it.

$ groot confirm 3f9a1c2e
...shown again in full...
Run exactly this? [y/N] y
executed: {"created": {...}}
```

- What runs is exactly what you saw: the model isn't asked again.
- Proposals expire after `GROOT_ACTION_TTL_MINUTES` (30).
- Holds are titled `Hold: ...`, last at most 12 hours, can't start in the past, and carry a marker. `remove_hold` refuses any event without that marker, so it can only delete Groot's own holds.
- A run that read mail may still propose a hold (mail is often why you want one), but never runs it unconfirmed.
- `groot actions` lists everything pending; the helper's menu bar menu shows each one in full, with Run and Reject.

## Memory

Memory no longer uses this flow (changed Dec 9 2026): say "Ariel is my
manager" and Groot saves it straight away and says "Noted: …". It's still
refused outright in any run that read mail, calendar invites or your screen,
so nothing other people wrote can become memory. Facts land under "Learned" in
`profile.md`, where you can edit or delete them, or say "forget that…".

## Not here: mail drafts

`scope.md` allows drafts only after deciding on real-account access, and the
default is to stay on the dedicated account. The assistant account's drafts
would be useless to you, so no draft tool ships.

## The done test

Two weeks of holds with no unwanted change. Every proposal, confirmation and
rejection is in the `pending_actions` table, with no questions or answers.
