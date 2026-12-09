#!/bin/bash
# Store the token printed by `claude setup-token` in .ocp/oauth-token (mode 600).
# Run it in your own terminal: it reads the token without echoing it.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TOKEN_FILE="$ROOT/.ocp/oauth-token"
mkdir -p "$ROOT/.ocp" && chmod 700 "$ROOT/.ocp"

read -r -s -p "Paste the token from 'claude setup-token': " token
echo
[ -n "$token" ] || { echo "No token given" >&2; exit 1; }

umask 077
printf '%s\n' "$token" > "$TOKEN_FILE"
chmod 600 "$TOKEN_FILE"
echo "Saved to $TOKEN_FILE"
