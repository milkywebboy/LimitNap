#!/bin/bash
# On a Mac, run this script from a clean checkout of the desired version.
# Only committed files from HEAD are packaged, including icons and Python support.
set -euo pipefail
cd "$(dirname "$0")/.."
work="$(mktemp -d "${TMPDIR:-/tmp}/limitnap-package.XXXXXXXX")"
cleanup() { rm -rf "$work"; }
trap cleanup EXIT
mkdir -p "$work/source" "$work/volume" dist
git archive --format=tar HEAD | tar -xf - -C "$work/source"

version="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$work/source/macos/Info.plist")"
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
file="LimitNap-$version.dmg"
if [[ -e "dist/$file" || -e "dist/$file.sha256" ]]; then
  echo "Refusing to overwrite dist/$file or its checksum" >&2
  exit 1
fi
app="$work/volume/LimitNap.app"
binary="$app/Contents/MacOS/LimitNap"
case "$(uname -m)" in
  arm64) other=x86_64 ;;
  x86_64) other=arm64 ;;
  *) echo "Unsupported host" >&2; exit 1 ;;
esac
(
  cd "$work/source"
  bash scripts/build.sh
  xcrun swiftc -swift-version 5 -O -target "$other-apple-macos13.0" macos/*.swift -o "$work/other"
  ditto dist/LimitNap.app "$app"
  xcrun lipo -create dist/LimitNap.app/Contents/MacOS/LimitNap "$work/other" -output "$binary"
  cp LICENSE "$app/Contents/Resources/"
)
xcrun lipo -verify_arch arm64 "$binary"
xcrun lipo -verify_arch x86_64 "$binary"
codesign --force --sign - "$app"
codesign --verify --all-architectures --strict "$app"
ln -s /Applications "$work/volume/Applications"
hdiutil create -quiet -volname "LimitNap $version" -srcfolder "$work/volume" -fs HFS+ -format UDZO "$work/$file"
hdiutil verify -quiet "$work/$file"
mv "$work/$file" "dist/$file"
(cd dist && shasum -a 256 "$file" | tee "$file.sha256")
