#!/bin/bash

# Required parameters:
# @raycast.schemaVersion 1
# @raycast.title Groot: Only Here
# @raycast.mode compact

# Optional parameters:
# @raycast.icon ⭐️
# @raycast.packageName Groot

# Flags the last answer as one your existing assistant couldn't have given.
exec "$HOME/.local/bin/groot" only-here
