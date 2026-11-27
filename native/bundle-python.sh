#!/bin/bash
set -euo pipefail

destination="${1:?Pass the app Resources directory}"
release=20261124
version=3.13.18
case "$(uname -m)" in
    arm64)
        target=aarch64
        digest=296f0903cccda15a5c9d3d8393cd2204718aeffd9b095a00f812d75c7b1c0967
        ;;
    x86_64)
        target=x86_64
        digest=bb16e167ec9e38368118ce3e43ba2c7852fea2cdba16e1852555a8997747f78a
        ;;
    *)
        printf 'Unsupported macOS architecture: %s\n' "$(uname -m)" >&2
        exit 1
        ;;
esac

archive="$(mktemp)"
trap 'rm -f "$archive"' EXIT
url="https://github.com/astral-sh/python-build-standalone/releases/download/$release/cpython-$version%2B$release-$target-apple-darwin-install_only_stripped.tar.gz"
curl --proto '=https' --fail --silent --show-error --location --retry 3 "$url" -o "$archive"
printf '%s  %s\n' "$digest" "$archive" | shasum -a 256 -c - >&2
tar -xzf "$archive" -C "$destination"
"$destination/python/bin/python3" -I -B -c 'import sys; print("Bundled Python", sys.version.split()[0])' >&2
