#!/bin/bash
set -euo pipefail

cd "$(dirname "$0")/.."
case "$(uname -m)" in
    arm64) arch=arm64 ;;
    x86_64) arch=x64 ;;
    *) exit 1 ;;
esac

./build.sh --bundle-python
app="dist/Duplicate Finder.app"
archive="$PWD/dist/DuplicateFinder-macOS-$arch.zip"
minimum="$(plutil -extract LSMinimumSystemVersion raw "$app/Contents/Info.plist")"
for binary in "$app/Contents/MacOS/DuplicateFinder" "$app/Contents/Resources/libNativeTrash.dylib"; do
    test "$(lipo -archs "$binary")" = "$(uname -m)"
    target="$(xcrun vtool -show-build "$binary" | awk '$1 == "minos" { print $2 }')"
    if [[ "$target" != "$minimum" ]]; then
        printf 'Unexpected macOS deployment target for %s: %s (expected %s)\n' "$binary" "$target" "$minimum" >&2
        exit 1
    fi
done
ditto -c -k --sequesterRsrc --keepParent "$app" "$archive"

scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT
relocation="$scratch/Relocated Apps"
mkdir -p "$relocation"
ditto -x -k "$archive" "$relocation"
relocated="$relocation/Duplicate Finder.app"
codesign --verify --strict --deep "$relocated"
python3 -B tests/check_macos_package.py "$relocated"
codesign --verify --strict --deep "$relocated"
printf '%s\n' "$archive"
