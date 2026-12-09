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
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
# The seedling icon, rendered by make-icon.sh from the buddy's own drawing.
cp "$HERE/AppIcon.icns" "$APP/Contents/Resources/AppIcon.icns"
# Apps opened at login get a bare PATH; OCP needs node and claude, so record
# where they are now. Rebuild after moving them (a new nvm version, say).
TOOL_PATH="/usr/bin:/bin:/usr/sbin:/sbin"
for tool in claude node; do
  if found="$(command -v "$tool")"; then TOOL_PATH="$(dirname "$found"):$TOOL_PATH"; fi
done
sed -e "s|__GROOT_REPO__|$REPO|" -e "s|__GROOT_TOOL_PATH__|$TOOL_PATH|" \
  "$HERE/Info.plist" > "$APP/Contents/Info.plist"
swiftc -O -swift-version 5 -parse-as-library -target arm64-apple-macos26.0 \
  -module-cache-path "$HERE/build/module-cache" \
  -o "$APP/Contents/MacOS/Groot" "$HERE"/Sources/*.swift 2>&1
# Signed with the "Groot Local" certificate (make-cert.sh) when it exists, so
# macOS keeps the microphone, Accessibility and Screen Recording permissions
# across rebuilds. Ad hoc otherwise, and they must be granted again each build.
if security find-certificate -c "Groot Local" >/dev/null 2>&1; then
  codesign --force --sign "Groot Local" "$APP"
else
  codesign --force --sign - "$APP"
  echo "Signed ad hoc: run clients/macos/make-cert.sh once to keep permissions across builds." >&2
fi
echo "Built $APP"
echo "Start it with: open \"$APP\""
