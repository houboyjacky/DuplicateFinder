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
test "$(lipo -archs "$app/Contents/MacOS/DuplicateFinder")" = "$(uname -m)"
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
