#!/bin/bash

# Required parameters:
# @raycast.schemaVersion 1
# @raycast.title Ask Groot
# @raycast.mode fullOutput

# Optional parameters:
# @raycast.icon 🌱
# @raycast.packageName Groot
# @raycast.argument1 { "type": "text", "placeholder": "Ask anything about your day" }

# A thin client: everything happens in the local service.
# This repo's own groot: nothing is installed outside the folder.
GROOT="$(cd "$(dirname "$0")/../.." && pwd)/.venv/bin/groot"
exec "$GROOT" ask --client raycast "$1"
