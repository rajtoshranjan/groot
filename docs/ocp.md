# Running Groot on a Claude Pro/Max subscription (OCP)

Without API access, Groot can use your Claude subscription through
[OCP](https://github.com/dtzp555-max/ocp) (Open Claude Proxy). OCP runs the
official `claude` command for each request and serves the result as an
OpenAI-compatible API on `127.0.0.1:3456`. Groot talks to it with the
`openai_compatible` provider.

Everything stays in this repo: OCP's source, your token and OCP's data live in
`.ocp/` (ignored by git). Nothing is installed globally and no login service is
added.

## Set it up

You need Node.js 22.13+ and Claude Code, logged in with your Pro/Max account.

```sh
deploy/ocp/setup.sh          # fetches OCP into .ocp/src at the reviewed commit
claude setup-token           # opens a browser; prints a long-lived token
deploy/ocp/save-token.sh     # paste it; stored in .ocp/oauth-token (mode 600)
```

Run `save-token.sh` in your own terminal: it reads the token without echoing it.

In `.env`:

```sh
GROOT_LLM_PROVIDER=openai_compatible
GROOT_COMPAT_BASE_URL=http://127.0.0.1:3456/v1
GROOT_COMPAT_MODEL=claude-opus-5-5
```

## Run it

Two terminals:

```sh
deploy/ocp/start.sh          # OCP on 127.0.0.1:3456
uv run groot serve           # Groot on 127.0.0.1:8765
```

Then `uv run groot ask "what's on tomorrow?"`. Check OCP itself with
`curl -s 127.0.0.1:3456/health`: `"authMode":"multi"` and `"auth":{"ok":true`.

## How it is locked down

`start.sh` sets these, and they matter:

| Setting | Why |
| --- | --- |
| `CLAUDE_AUTH_MODE=multi` | Empties Claude Code's built-in tools (Bash, WebFetch, file access) for **every** request. In OCP's default mode, a request with no tools, which is how Groot writes the briefing and triages mail, runs with those tools pre-approved on prompts holding your mail. That would give a malicious email a way out. |
| `CLAUDE_BIND=127.0.0.1` | Reachable only from this machine. Loopback is trusted, so Groot needs no OCP key. |
| `HOME=.ocp/home` | OCP's database, scratch homes and logs stay in this repo. |
| `CLAUDE_CODE_OAUTH_TOKEN` from `.ocp/oauth-token` | Your token is read from the file, not the keychain, and exported rather than passed as an argument, so it never appears in `ps`. |
| `CLAUDE_CACHE_TTL=0` | No response cache, so prompts are not kept. |

Also checked in OCP at the pinned commit: when Groot sends tools, the `claude`
process gets exactly those (`--tools "" --strict-mcp-config`), so none of your
own Claude Code connectors load; sessions are not saved
(`--no-session-persistence`); and its usage records hold character counts, not
text. Groot refuses plain-http model URLs that aren't on this machine.

Don't use OCP's `setup.mjs`: it installs a login service and runs in its
default auth mode.

## What changes compared with the API

- **Slower.** Every request starts a `claude` process: expect a few seconds more per answer.
- **Token counts are whatever OCP reports.** The request log still records latency and tools; treat its token numbers as rough.
- **Your plan's limits apply.** Groot's requests share your Pro usage limits with your own Claude use. A morning briefing is two or more requests (mail triage, then the text).
- **Terms.** Pro/Max are per-person plans. Keep this to yourself, on your own machine. OCP notes that Anthropic has announced, then paused, changes to how scripted `claude -p` use is billed.

## Updating OCP

`deploy/ocp/setup.sh` pins one commit. To move to a newer one, read what
changed in how it builds the `claude` command (`buildCliArgs` in
`server.mjs`), then update `OCP_COMMIT` in the script.

## Removing it

Stop `start.sh`, then delete `.ocp/`. If you no longer need the token from
`claude setup-token`, revoke it in your Claude account settings.
