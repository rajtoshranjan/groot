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
exec "$HOME/.local/bin/groot" ask --client raycast "$1"
