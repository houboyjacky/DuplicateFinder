#!/bin/bash
set -euo pipefail

cd "$(dirname "$0")"
version="$(cat VERSION)"
if [[ $# -gt 1 || ( $# -eq 1 && "${1:-}" != "--bundle-python" ) ]]; then
    printf 'Usage: %s [--bundle-python]\n' "$0" >&2
    exit 2
fi
python_bin="${PYTHON_BIN:-$(command -v python3)}"
"$python_bin" -c 'import sys; assert sys.version_info >= (3, 9), "Python 3.9+ is required"'
python_bin="$("$python_bin" -c 'import sys; print(sys.executable)')"
mkdir -p dist
stage="$(mktemp -d "$PWD/dist/.build.XXXXXXXX")"
trap 'rm -rf "$stage"' EXIT
name="Duplicate Finder.app"
contents="$stage/$name/Contents"
resources="$contents/Resources"
mkdir -p "$resources/web" "$contents/MacOS" "$stage/AppIcon.iconset"

if [[ ${1:-} == --bundle-python ]]; then
    native/bundle-python.sh "$resources"
    bundled_python="python/bin/python3"
fi

cp scanner.py LICENSE "$resources/"
cp web/* "$resources/web/"
sips -Z 128 assets/logo.png --out "$resources/web/logo.png" >/dev/null

for size in 16 32 128 256 512; do
    sips -z "$size" "$size" assets/logo.png --out "$stage/AppIcon.iconset/icon_${size}x${size}.png" >/dev/null
    double=$((size * 2))
    sips -z "$double" "$double" assets/logo.png --out "$stage/AppIcon.iconset/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns "$stage/AppIcon.iconset" -o "$resources/AppIcon.icns"

"$python_bin" - "$contents/Info.plist" "${bundled_python:-$python_bin}" "$version" <<'PY'
import plistlib, sys

with open(sys.argv[1], "wb") as out:
    plistlib.dump({
        "CFBundleName": "Duplicate Finder",
        "CFBundleDisplayName": "Duplicate Finder",
        "CFBundleExecutable": "DuplicateFinder",
        "CFBundleIdentifier": "local.duplicates.finder",
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": sys.argv[3],
        "CFBundleVersion": sys.argv[3],
        "CFBundleIconFile": "AppIcon.icns",
        "LSMinimumSystemVersion": "12.0",
        "NSHighResolutionCapable": True,
        "PythonExecutable": sys.argv[2],
    }, out)
PY
deployment_target=12.0
xcrun swiftc -target "$(uname -m)-apple-macosx$deployment_target" -O \
    native/main.swift native/ScanStore.swift -o "$contents/MacOS/DuplicateFinder"
xcrun clang -mmacosx-version-min="$deployment_target" -O2 -dynamiclib -framework Foundation \
    native/Trash.m -o "$resources/libNativeTrash.dylib"
codesign --force --sign - "$stage/$name"

# Swap only after compilation and signing succeed.
if [[ -e "dist/$name" ]]; then
    mv "dist/$name" "$stage/previous.app"
fi
if ! mv "$stage/$name" "dist/$name"; then
    if [[ -e "$stage/previous.app" ]]; then
        mv "$stage/previous.app" "dist/$name"
    fi
    exit 1
fi
printf '%s\n' "$PWD/dist/$name"
