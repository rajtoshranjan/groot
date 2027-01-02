# Events and email

Groot can add, move and cancel events on your calendars and send email, through
Google's own Calendar and Gmail MCP servers. What you ask for and can be undone it does;
email, cancelling, and whatever you didn't ask for it shows you in full first, and runs exactly as
shown once you confirm it ([when Groot asks](approvals.md)). Both are off until you turn them on.

## Turn it on

1. **Calendar.** For each calendar Groot should change, open its settings in
   Google Calendar → Share with specific people → set the assistant account to
   **Make changes to events**. A subscribed calendar (an Outlook or iCal link)
   can't be changed: Google refuses.
2. **Scopes.** In the Google Cloud project, add `calendar.events` and, to send
   mail, `gmail.send` (Data access; see [Google setup](google-setup.md)).
3. **Settings.** In `.env`:

   ```
   GROOT_CALENDAR_WRITES_ENABLED=true
   GROOT_MAIL_SEND_ENABLED=true
   ```

4. Sign in again (`groot google-login`), then restart Groot.

## What it does

```
$ groot ask "move my 1:1 with Ariel to Friday at 3"
Moved: "1:1 Ariel" is Friday 15:00 to 15:30 now, and Ariel has the update.

$ groot ask "tell Ariel the deck comes Friday"
Here's the email to Ariel. It goes once you confirm.

Proposed action 7c1e…: rules__send_email (irreversible_write)
  to: ariel@example.com
  subject: The deck
  body: Hi Ariel, the deck comes on Friday.
```

- **New events** go on the first calendar in `GROOT_GOOGLE_CALENDAR_ID`. Guests
  you name get Google's invitation; an event only you are on sends nothing.
- **Moving, renaming and cancelling** work only on events from your calendars,
  using the id and calendar Groot read them with. The change carries the event's
  title and start as they are now; if they no longer match when it runs,
  nothing is changed. Guests are told about the change.
- **Email** is plain text from the **assistant account's** address, to plain
  addresses only, at most 20 recipients. Nothing is attached and no signature
  is added.
- **An answer** stays in the conversation of the message it answers. It goes only to who
  the proposal names, never to everybody by itself. If that message's subject isn't the
  one you were shown, nothing is sent.

| Tool | Level | Can be undone | When you ask for it |
| --- | --- | --- | --- |
| `create_event` | `reversible_write` | Cancel it | Done |
| `update_event` | `reversible_write` | Change it back | Done |
| `delete_event` | `irreversible_write` | No: guests are told | Shown first |
| `send_email` | `irreversible_write` | No | Shown first |

Somebody you write to often? Choose **Always Allow…** on a mail to them, and the next ones go without a
card. Mail to anybody else still waits ([what you always allow](approvals.md#what-you-always-allow)).

## Things to know

- A question that read mail or invites may still propose an event or an email
  (that is often why you want one). Read the proposal before you confirm it:
  text other people wrote could try to steer what Groot writes.
- The proposal, including an email's whole text, is kept in Groot's local
  database with the action's result, like a hold's title.
- Groot never gets permission to change, draft or delete mail
  (`gmail.modify`, `gmail.compose`).
