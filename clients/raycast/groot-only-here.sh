#!/bin/bash

# Required parameters:
# @raycast.schemaVersion 1
# @raycast.title Groot: Only Here
# @raycast.mode compact

# Optional parameters:
# @raycast.icon ⭐️
# @raycast.packageName Groot

# Flags the last answer as one your existing assistant couldn't have given.
# This repo's own groot: nothing is installed outside the folder.
GROOT="$(cd "$(dirname "$0")/../.." && pwd)/.venv/bin/groot"
exec "$GROOT" only-here
