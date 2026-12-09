#!/bin/bash

# Required parameters:
# @raycast.schemaVersion 1
# @raycast.title Groot: Pending Actions
# @raycast.mode fullOutput

# Optional parameters:
# @raycast.icon 📝
# @raycast.packageName Groot

# Lists writes waiting for you, each shown in full.
exec "$HOME/.local/bin/groot" actions
