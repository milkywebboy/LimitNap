#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
APP="dist/LimitNap.app"
RES="$APP/Contents/Resources"
mkdir -p "$RES/limitnap" "$RES/BrandAssets" "$APP/Contents/MacOS"
cp macos/BrandAssets/*.svg "$RES/BrandAssets/"
cp NOTICE "$RES/"
cp desktop-bridge bridge.py "$RES/"
chmod 755 "$RES/desktop-bridge"
cp limitnap/*.py "$RES/limitnap/"
cp macos/Info.plist "$APP/Contents/"
xcrun swiftc -swift-version 5 -O -target "$(uname -m)-apple-macos13.0" macos/*.swift -o "$APP/Contents/MacOS/LimitNap"
"$APP/Contents/MacOS/LimitNap" --icon dist/AppIcon.iconset
iconutil -c icns dist/AppIcon.iconset -o "$RES/AppIcon.icns"
codesign --force --sign - "$APP"
codesign --verify --strict "$APP"
echo "Built $APP"
