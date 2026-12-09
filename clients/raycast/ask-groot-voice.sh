#!/bin/bash

# Required parameters:
# @raycast.schemaVersion 1
# @raycast.title Ask Groot (voice)
# @raycast.mode fullOutput

# Optional parameters:
# @raycast.icon 🎙️
# @raycast.packageName Groot
# @raycast.argument1 { "type": "text", "placeholder": "Press your dictation key and speak" }

# Same as Ask Groot, logged as voice so `groot stats` shows how often you choose it.
# This repo's own groot: nothing is installed outside the folder.
GROOT="$(cd "$(dirname "$0")/../.." && pwd)/.venv/bin/groot"
exec "$GROOT" ask --client voice "$1"
