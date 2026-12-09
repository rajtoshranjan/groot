#!/usr/bin/env bash
# Builds the hold-to-talk helper into clients/macos/build/Groot.app.
# Needs macOS 26 and the Xcode command line tools (`xcode-select --install`).
# Everything stays in this folder; the app finds Groot through the repo path
# written into its Info.plist, so rebuild if you move the repo.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
APP="$HERE/build/Groot.app"

if [[ ! -x "$REPO/.venv/bin/groot" ]]; then
  echo "Install Groot first: (cd \"$REPO\" && uv sync)" >&2
  exit 1
fi

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS"
sed "s|__GROOT_REPO__|$REPO|" "$HERE/Info.plist" > "$APP/Contents/Info.plist"
swiftc -O -swift-version 5 -parse-as-library -target arm64-apple-macos26.0 \
  -module-cache-path "$HERE/build/module-cache" \
  -o "$APP/Contents/MacOS/Groot" "$HERE/Groot.swift" 2>&1
# Ad-hoc signature: macOS asks for the microphone once per build.
codesign --force --sign - "$APP"
echo "Built $APP"
echo "Start it with: open \"$APP\""
