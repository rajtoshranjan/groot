#!/bin/bash
# Run OCP in the foreground, confined to this repo's .ocp/ directory.
#
# HOME points into .ocp/home, so OCP's database, scratch homes and logs live
# there. Your subscription token comes from .ocp/oauth-token, not the keychain.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
OCP_DIR="$ROOT/.ocp"
TOKEN_FILE="$OCP_DIR/oauth-token"

[ -f "$OCP_DIR/src/server.mjs" ] || { echo "Run deploy/ocp/setup.sh first" >&2; exit 1; }
[ -s "$TOKEN_FILE" ] || { echo "No token: run 'claude setup-token', then deploy/ocp/save-token.sh" >&2; exit 1; }

# Multi mode empties Claude Code's built-in tools on every request. In OCP's
# default mode, a request without tools (Groot's briefing and mail triage) runs
# with Bash, WebFetch and file tools pre-approved, on prompts holding your mail.
# Loopback stays trusted, so Groot needs no OCP key.
export CLAUDE_AUTH_MODE=multi
export CLAUDE_BIND=127.0.0.1
export CLAUDE_PROXY_PORT="${OCP_PORT:-3456}"
export CLAUDE_CACHE_TTL=0
export CLAUDE_BIN="$(command -v claude)"
export DISABLE_AUTOUPDATER=1
# Exported, not passed as an argument, so the token never shows up in `ps`.
CLAUDE_CODE_OAUTH_TOKEN="$(<"$TOKEN_FILE")"
export CLAUDE_CODE_OAUTH_TOKEN
export HOME="$OCP_DIR/home"

exec node "$OCP_DIR/src/server.mjs"
