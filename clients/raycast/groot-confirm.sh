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
exec "$HOME/.local/bin/groot" confirm --yes "$1"
