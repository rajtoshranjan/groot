#!/usr/bin/env bash
# Renders Groot's icon from the buddy's seedling (Sources/Buddy.swift):
#   clients/macos/AppIcon.icns     the helper's app icon (build.sh bundles it)
#   docs/assets/groot-icon.png     1024 x 1024, for the repo and anywhere else
#   docs/assets/groot-social.png   1280 x 640, GitHub's social preview
# Rerun after changing the seedling's look, and commit the results.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
WORK="$HERE/build/icon"
rm -rf "$WORK"
mkdir -p "$WORK"

swiftc -O -swift-version 5 -target arm64-apple-macos26.0 \
  -module-cache-path "$HERE/build/module-cache" \
  -o "$WORK/render" "$HERE/icon/main.swift" "$HERE/Sources/Buddy.swift" 2>&1
"$WORK/render" "$WORK/AppIcon.iconset" "$REPO/docs/assets"
iconutil -c icns -o "$HERE/AppIcon.icns" "$WORK/AppIcon.iconset"
echo "Wrote clients/macos/AppIcon.icns, docs/assets/groot-icon.png and docs/assets/groot-social.png"
