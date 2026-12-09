#!/bin/bash

# Required parameters:
# @raycast.schemaVersion 1
# @raycast.title Talk to Groot
# @raycast.mode silent

# Optional parameters:
# @raycast.icon 🎙️
# @raycast.packageName Groot

# One press: a chime, you speak, a second chime, and Groot answers aloud.
# Speech is recognised on this Mac; nothing but the text question leaves it.
# This repo's own groot: nothing is installed outside the folder.
GROOT="$(cd "$(dirname "$0")/../.." && pwd)/.venv/bin/groot"
exec "$GROOT" talk
