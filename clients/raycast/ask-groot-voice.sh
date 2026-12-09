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
exec "$HOME/.local/bin/groot" ask --client voice "$1"
