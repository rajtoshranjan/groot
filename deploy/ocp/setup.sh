#!/bin/bash
# Fetch OCP (Open Claude Proxy) into .ocp/src at the commit that was reviewed
# for Groot. Everything OCP touches stays under .ocp/ in this repo.
set -euo pipefail

OCP_REPO="https://github.com/dtzp555-max/ocp.git"
# Reviewed 9 Dec 2026: tool requests run with built-in tools emptied, prompts
# are not written to disk, sessions are not persisted. Re-review before bumping.
OCP_COMMIT="b8f871f00e6a506a58c003b49e930f4694078903"

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
OCP_DIR="$ROOT/.ocp"

command -v node >/dev/null || { echo "Node.js 22.13+ is required" >&2; exit 1; }
node -e 'const [a,b]=process.versions.node.split(".").map(Number);
  process.exit((a===22&&b>=13)||(a===23&&b>=4)||a>23?0:1)' \
  || { echo "Node.js 22.13+ (or 23.4+) is required, found $(node --version)" >&2; exit 1; }
command -v claude >/dev/null || { echo "Claude Code (the claude command) is required" >&2; exit 1; }

mkdir -p "$OCP_DIR/home"
chmod 700 "$OCP_DIR" "$OCP_DIR/home"

if [ ! -d "$OCP_DIR/src/.git" ]; then
  git clone --quiet "$OCP_REPO" "$OCP_DIR/src"
fi
git -C "$OCP_DIR/src" fetch --quiet origin "$OCP_COMMIT"
git -C "$OCP_DIR/src" -c advice.detachedHead=false checkout --quiet "$OCP_COMMIT"
echo "OCP is at $(git -C "$OCP_DIR/src" rev-parse --short HEAD) in $OCP_DIR/src"

if [ ! -s "$OCP_DIR/oauth-token" ]; then
  echo
  echo "Next: create a token for your Claude subscription and save it:"
  echo "  claude setup-token"
  echo "  deploy/ocp/save-token.sh"
fi
