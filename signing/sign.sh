#!/bin/bash
# Signs a built app for giving out: every program and library on its own, from the inside out, with Apple's hardened runtime.
#   signing/sign.sh <Cloud9Music.app> "<certificate name>" [entitlements for the app itself]
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; APP="$1"; WHO="$2"; OWN="${3:-}"
sign() { codesign --force --options runtime --timestamp --sign "$WHO" "$@" 2>&1 | { grep -v "replacing existing signature" || true; }; }
xattr -cr "$APP"
LIST="$(mktemp)"; trap 'rm -f "$LIST"' EXIT
find "$APP/Contents" -type f -print0 | xargs -0 file -0 -- | tr '\0' '\t' | awk -F'\t' '$2 ~ /Mach-O/ && $1 !~ /\(for arch/ {print $1}' | sort -u > "$LIST"
echo "→ Signing $(wc -l < "$LIST" | tr -d ' ') parts..."
while IFS= read -r f; do
  case "$f" in
    "$APP/Contents/MacOS/"*) ;;                                      # the app itself, last
    */bin/deno) sign --entitlements "$HERE/helper.entitlements" "$f" ;;
    *) sign "$f" ;;
  esac
done < "$LIST"
find "$APP/Contents/Frameworks" -type d -name "*.framework" -prune -print0 | while IFS= read -r -d '' f; do sign "$f"; done
if [ -n "$OWN" ]; then sign --entitlements "$OWN" "$APP"; else sign "$APP"; fi
codesign --verify --deep --strict "$APP"
echo "✓ Signed by $(codesign -dvv "$APP" 2>&1 | sed -n 's/^Authority=//p' | head -1)"
