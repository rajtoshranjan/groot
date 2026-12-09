#!/bin/bash

# Required parameters:
# @raycast.schemaVersion 1
# @raycast.title Groot: Confirm Action
# @raycast.mode fullOutput

# Optional parameters:
# @raycast.icon ✅
# @raycast.packageName Groot
# @raycast.argument1 { "type": "text", "placeholder": "action id, from the answer or Pending Actions" }

# Runs exactly the action you were shown, by its id. Nothing else can run it.
# This repo's own groot: nothing is installed outside the folder.
GROOT="$(cd "$(dirname "$0")/../.." && pwd)/.venv/bin/groot"
exec "$GROOT" confirm --yes "$1"
