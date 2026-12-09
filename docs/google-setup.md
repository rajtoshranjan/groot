# Connecting Google Calendar and Gmail

Groot reads your calendar and mail through Google's official MCP servers,
signed in as a **dedicated assistant account**, never your real one. Your real
calendar is shared to that account read-only, and Gmail filters forward only
the mail you choose.

| Server | URL |
| --- | --- |
| Calendar | `https://calendarmcp.googleapis.com/mcp/v1` |
| Gmail | `https://gmailmcp.googleapis.com/mcp/v1` |

Checked against Google's guide on 9 Dec 2026:
<https://developers.google.com/workspace/guides/configure-mcp-servers>

## 1. The assistant account

1. Create a new Google account for the assistant and turn on 2-step verification.
2. In your **real** calendar: Settings → your calendar → Share with specific people → add the assistant account with **See all event details**.
3. Put your real address in `.env` as `GROOT_GOOGLE_CALENDAR_ID`.
4. In your **real** Gmail, add the assistant account as a forwarding address, then create filters that forward only matching new mail. Never forward OTPs, password resets, bank, ID or medical mail. Groot's safety rules drop those too, as a second line.

## 2. The Google Cloud project (signed in as the assistant account)

1. Create a project in the Google Cloud console.
2. Enable these APIs: `calendarmcp.googleapis.com`, `calendar-json.googleapis.com`, `gmailmcp.googleapis.com` and `gmail.googleapis.com`.
3. Google Auth Platform → Branding/Audience: set up the consent screen as External and **publish it "In production"**. In Testing status, grants expire after 7 days. Expect a one-time "unverified app" warning when you sign in; click through it.
4. Data access: add only the scopes you use:

   | Scope | When |
   | --- | --- |
   | `calendar.events.readonly` | always (Phases 1–4) |
   | `gmail.readonly` | with mail on (Phase 2) |
   | `calendar.events` | only with holds on (Phase 5); replaces the read-only calendar scope |

   Never add `gmail.modify`, `gmail.compose` or `gmail.send`.
5. Clients → Create client → **Web application**:
   - Authorised redirect URI: `http://127.0.0.1:8766/oauth2/callback`
   - Tick **Use this client for an AI-powered agent**. Without it, calls fail with a generic `invalid token` error.
6. Copy the client ID and secret into `.env` as `GROOT_GOOGLE_CLIENT_ID` and `GROOT_GOOGLE_CLIENT_SECRET`.

## 3. Sign in

```sh
uv run groot google-login
```

Sign in as the **assistant account**. Groot asks only for the scopes your
settings need (`GROOT_MAIL_ENABLED`, `GROOT_HOLDS_ENABLED`) and prints them. The
refresh token is stored in `~/.groot/google-token.json` (mode 600). Then set
`GROOT_GOOGLE_SOURCE=google` and restart the service.

Changing `GROOT_MAIL_ENABLED` or `GROOT_HOLDS_ENABLED` changes the scopes, so
run `groot google-login` again afterwards.

## If it doesn't work

- `invalid token`: the AI-agent box on the OAuth client isn't ticked.
- `invalid_grant` after a week: the app is still in Testing; publish it and sign in again.
- `insufficient scope`: you turned on mail or holds without signing in again.
- The MCP server rejects the account type: `scope.md` says to try the Workspace CLI next. Only `integrations/google/` changes: write another `CalendarSource` or `MailSource`.
