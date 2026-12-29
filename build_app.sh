#!/bin/bash
# Builds the standalone "Cloud9Music.app" into dist/.
# Everything is bundled (Python, yt-dlp, ffmpeg, deno); the app keeps yt-dlp updated by itself.
set -euo pipefail
cd "$(dirname "$0")"

./setup.sh                                   # Python env + the versions in requirements.txt, ffmpeg, models

PY=.venv/bin/python
SITE="$($PY -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')"

echo "→ Staging yt-dlp, ffmpeg and deno..."
rm -rf build/stage && mkdir -p build/stage/pylib build/stage/bin
cp -R "$SITE/yt_dlp" "$SITE/yt_dlp_ejs" "$SITE"/yt_dlp-*.dist-info "$SITE"/yt_dlp_ejs-*.dist-info build/stage/pylib/
find build/stage/pylib -name __pycache__ -prune -exec rm -rf {} +
# Precompiled, valid regardless of file dates (the bundle is read-only at runtime).
$PY -m compileall -q --invalidation-mode unchecked-hash build/stage/pylib
cp "$(readlink -f .venv/bin/ffmpeg)" build/stage/bin/ffmpeg
cp "$(readlink -f .venv/bin/deno)" build/stage/bin/deno
chmod +x build/stage/bin/*

echo "→ Drawing icon..."
# Pillow only draws the icon: it never goes into the app. Pinned and checked like the packages in requirements.txt.
PILLOW_PIN="pillow==13.0.0 --hash=sha256:fc481f742ccda20e9ed760b8f978dff50f2a4e9bc253ac167fb0a05b0783ef52"
rm -rf build/icon-tools
.tools/bin/uv pip install -q --python "$PY" --target build/icon-tools --no-deps --only-binary :all: --require-hashes -r <(echo "$PILLOW_PIN")
PYTHONPATH=build/icon-tools $PY make_icon.py build/icon.icns

echo "→ Building app (takes a minute or two)..."
.venv/bin/pyinstaller --noconfirm --clean --log-level WARN \
  --distpath dist --workpath build/pyinstaller Cloud9Music.spec

rm -rf "dist/Cloud9Music"                    # the plain folder; the .app is what you want
# Strip Finder/extended-attribute metadata (codesign rejects it), then sign locally.
# With the "Cloud9Music Signing" certificate in your keychain, every build carries the same signature, so
# macOS remembers the app's permissions (Downloads folder, drives) across updates. Without it: ad-hoc, and
# macOS asks again after each install.
xattr -cr "dist/Cloud9Music.app"
IDENTITY="Cloud9Music Signing"
if security find-identity -p codesigning 2>/dev/null | grep -q "\"$IDENTITY\""; then
  SIGN="$IDENTITY"; echo "→ Signing with \"$IDENTITY\"..."
else
  SIGN="-"; echo "→ No \"$IDENTITY\" certificate in the keychain: signing ad-hoc."
fi
# iCloud Drive (Documents) re-tags the folder faster than codesign can run, so sign a copy outside it.
SIGNDIR="$(mktemp -d "${TMPDIR:-/tmp}/c9sign.XXXX")"
ditto --noextattr --noqtn "dist/Cloud9Music.app" "$SIGNDIR/Cloud9Music.app"
xattr -cr "$SIGNDIR/Cloud9Music.app"
codesign --force --deep --sign "$SIGN" "$SIGNDIR/Cloud9Music.app"
rm -rf "dist/Cloud9Music.app" && ditto "$SIGNDIR/Cloud9Music.app" "dist/Cloud9Music.app" && rm -rf "$SIGNDIR"
codesign --verify --deep "dist/Cloud9Music.app"
echo "✓ Built: dist/Cloud9Music.app ($(du -sh "dist/Cloud9Music.app" | cut -f1))"
if [[ "${1:-}" == "--beta" ]]; then          # also a zip to hand out
  # The zip opens to a "Cloud9Music Beta" folder: the app and the user guide
  rm -rf dist/Cloud9Music-beta.zip "build/Cloud9Music Beta" && mkdir -p "build/Cloud9Music Beta"
  ditto "dist/Cloud9Music.app" "build/Cloud9Music Beta/Cloud9Music.app"
  cp "Cloud9Music User Guide.pdf" "build/Cloud9Music Beta/"
  ditto -c -k --keepParent "build/Cloud9Music Beta" dist/Cloud9Music-beta.zip
  rm -rf "build/Cloud9Music Beta"
  echo "✓ For testers: dist/Cloud9Music-beta.zip ($(du -sh dist/Cloud9Music-beta.zip | cut -f1))"
fi
# Every build also checks the beta service's TLS and the Beta 1.0 cut-off; a problem here doesn't stop the build.
if [ -x beta-service/upkeep.sh ]; then       # only in the private project
  echo "→ Beta service check..."
  beta-service/upkeep.sh || echo "  (beta service check didn't pass: see above)"
fi
echo "  Drag it into your Applications folder."
