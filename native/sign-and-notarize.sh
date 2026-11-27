#!/bin/bash
set -euo pipefail
umask 077

app="${1:?Pass the built app path}"
: "${MACOS_CERTIFICATE_P12_BASE64:?Missing Developer ID certificate}"
: "${MACOS_CERTIFICATE_PASSWORD:?Missing certificate password}"
: "${APPLE_NOTARY_KEY_P8_BASE64:?Missing App Store Connect API key}"
: "${APPLE_NOTARY_KEY_ID:?Missing App Store Connect key ID}"
: "${APPLE_NOTARY_ISSUER_ID:?Missing App Store Connect issuer ID}"

scratch="$(mktemp -d)"
keychain="$scratch/signing.keychain-db"
cleanup() {
    security delete-keychain "$keychain" >/dev/null 2>&1 || true
    rm -rf "$scratch"
}
trap cleanup EXIT

printf '%s' "$MACOS_CERTIFICATE_P12_BASE64" | base64 -D > "$scratch/certificate.p12"
printf '%s' "$APPLE_NOTARY_KEY_P8_BASE64" | base64 -D > "$scratch/notary.p8"
password="$(openssl rand -hex 32)"
security create-keychain -p "$password" "$keychain"
security set-keychain-settings -lut 3600 "$keychain"
security unlock-keychain -p "$password" "$keychain"
security import "$scratch/certificate.p12" -f pkcs12 -k "$keychain" \
    -P "$MACOS_CERTIFICATE_PASSWORD" -T /usr/bin/codesign
security set-key-partition-list -S apple-tool:,apple:,codesign: -s -k "$password" "$keychain" >/dev/null
identity="$(security find-identity -v -p codesigning "$keychain" | awk '/"Developer ID Application:/ {print $2}')"
if [[ ! "$identity" =~ ^[A-Fa-f0-9]{40}$ ]]; then
    printf 'The signing keychain must contain one valid Developer ID Application identity.\n' >&2
    exit 1
fi

# Sign the portable Python executables, extension modules and shared libraries first.
sign=(codesign --force --sign "$identity" --keychain "$keychain" --timestamp --options runtime)
while IFS= read -r -d '' component; do
    kind="$(file -b "$component")"
    if [[ "$kind" == Mach-O* ]]; then
        "${sign[@]}" "$component"
    fi
done < <(find "$app/Contents/Resources" -type f \( -perm -100 -o -name '*.dylib' -o -name '*.so' \) -print0)
"${sign[@]}" "$app"
codesign --verify --strict --deep "$app"

ditto -c -k --sequesterRsrc --keepParent "$app" "$scratch/submit.zip"
notary=(--key "$scratch/notary.p8" --key-id "$APPLE_NOTARY_KEY_ID" --issuer "$APPLE_NOTARY_ISSUER_ID")
submitted=true
xcrun notarytool submit "$scratch/submit.zip" "${notary[@]}" --wait --timeout 20m \
    --output-format json > "$scratch/result.json" || submitted=false
status="$(plutil -extract status raw "$scratch/result.json" 2>/dev/null || true)"
if [[ "$submitted" != true || "$status" != Accepted ]]; then
    submission="$(plutil -extract id raw "$scratch/result.json" 2>/dev/null || true)"
    if [[ -n "$submission" ]]; then
        xcrun notarytool log "$submission" "${notary[@]}" || true
    fi
    printf 'Apple notarization did not finish with Accepted status.\n' >&2
    exit 1
fi
xcrun stapler staple "$app"
xcrun stapler validate "$app"
