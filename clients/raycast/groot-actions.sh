#!/bin/bash

# Required parameters:
# @raycast.schemaVersion 1
# @raycast.title Groot: Pending Actions
# @raycast.mode fullOutput

# Optional parameters:
# @raycast.icon 📝
# @raycast.packageName Groot

# Lists writes waiting for you, each shown in full.
# This repo's own groot: nothing is installed outside the folder.
GROOT="$(cd "$(dirname "$0")/../.." && pwd)/.venv/bin/groot"
exec "$GROOT" actions
