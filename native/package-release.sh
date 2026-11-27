#!/bin/bash
set -euo pipefail

cd "$(dirname "$0")/.."
if [[ $# -gt 1 || ( $# -eq 1 && "${1:-}" != "--notarize" ) ]]; then
    printf 'Usage: %s [--notarize]\n' "$0" >&2
    exit 2
fi
notarize=${1:-}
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
if [[ "$notarize" == --notarize ]]; then
    ./native/sign-and-notarize.sh "$app"
fi
ditto -c -k --sequesterRsrc --keepParent "$app" "$archive"

scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT
relocation="$scratch/Relocated Apps"
mkdir -p "$relocation"
ditto -x -k "$archive" "$relocation"
relocated="$relocation/Duplicate Finder.app"
codesign --verify --strict --deep "$relocated"
python3 -B tests/check_macos_package.py "$relocated"
if [[ "$notarize" == --notarize ]]; then
    xcrun stapler validate "$relocated"
    spctl --assess --type execute --verbose=2 "$relocated"
fi
codesign --verify --strict --deep "$relocated"
printf '%s\n' "$archive"
