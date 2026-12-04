#!/bin/bash
# 把 build/dist/Story Video Maker.app 包成 .dmg（打開後把程式拖進「應用程式」）。
set -euo pipefail
cd "$(dirname "$0")"
VER=$(python3 -c "import json;print(json.load(open('store_identity.json'))['version'].rsplit('.',1)[0])")
APP="dist/Story Video Maker.app"
OUT="dist/StoryVideoMaker-${VER}-mac-arm64.dmg"
STAGE="dist/dmg"
rm -rf "$STAGE" "$OUT"
mkdir -p "$STAGE"
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/應用程式"
cp mac/安裝說明.txt "$STAGE/安裝說明.txt"
hdiutil create -volname "Story Video Maker" -srcfolder "$STAGE" -ov -format UDZO "$OUT"
echo "DMG: $OUT"
