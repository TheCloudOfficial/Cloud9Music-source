#!/bin/bash
# One-time setup (safe to re-run): installs a modern Python, yt-dlp, ffmpeg and deno
# into this folder. Nothing is installed system-wide except uv's Python cache.
set -euo pipefail
cd "$(dirname "$0")"

# 1. Bootstrap uv (fast Python/package manager) using the system Python. Checked against its SHA-256 like the rest; to
#    update: change the version and the checksum of its macosx_11_0_arm64 file from https://pypi.org/project/uv/#files
UV_PIN="uv==0.13.7 --hash=sha256:f91a229093163eefca89ea1b220a221d64c3beade05d03519a6584d1797a5a5f"
if [ ! -x .tools/bin/uv ]; then
  echo "→ Installing uv..."
  /usr/bin/python3 -m venv .tools
  .tools/bin/pip install -q --disable-pip-version-check --only-binary :all: --require-hashes -r <(echo "$UV_PIN")
fi
UV=.tools/bin/uv

# 2. A modern Python (current yt-dlp needs 3.10+, macOS ships 3.9).
if [ ! -x .venv/bin/python ]; then
  echo "→ Creating Python 3.12 environment..."
  "$UV" venv --python 3.12 .venv
fi

# 3. Dependencies: the exact versions in requirements.txt, each checked against its SHA-256, so a build can be made
#    again from the same parts. PyAV isn't in it on purpose (see lyrics.py), hence --no-deps.
#    ./setup.sh --update gets the newest of everything and rewrites requirements.txt: run the tests afterwards.
if [ "${1:-}" = "--update" ]; then
  echo "→ Getting the newest version of everything..."
  "$UV" pip install --python .venv/bin/python -q -U "yt-dlp[default]" deno flask mutagen essentia numpy pyrekordbox torch demucs shazamio faster-whisper pywebview pyinstaller
  "$UV" pip freeze --python .venv/bin/python | grep -v "^av==" > .tools/versions.in
  "$UV" pip compile -q --python .venv/bin/python --no-deps --generate-hashes --no-header --no-annotate -o requirements.txt .tools/versions.in
else
  echo "→ Installing the versions in requirements.txt..."
  "$UV" pip install --python .venv/bin/python -q --no-deps --require-hashes -r requirements.txt
fi

# 4. ffmpeg: a pinned static build for Apple silicon (Developer ID signed by Martin Riedl), checked against its
#    SHA-256 before use. To update: change the version, URL and checksum from https://ffmpeg.martin-riedl.de
FFMPEG_VER=9.1
FFMPEG_URL=https://ffmpeg.martin-riedl.de/download/macos/arm64/1795207104_9.1/ffmpeg.zip
FFMPEG_SHA=1f66e9a690a7f1c9e60b012379f8869c11818d1797f45b21dbb2f2564ba61ae1
if [ ! -x ".tools/ffmpeg-$FFMPEG_VER/ffmpeg" ]; then
  echo "→ Downloading ffmpeg $FFMPEG_VER..."
  curl -sSfL "$FFMPEG_URL" -o .tools/ffmpeg.zip
  echo "$FFMPEG_SHA  .tools/ffmpeg.zip" | shasum -a 256 -c - >/dev/null || { echo "✗ ffmpeg checksum mismatch"; rm -f .tools/ffmpeg.zip; exit 1; }
  unzip -oq .tools/ffmpeg.zip -d ".tools/ffmpeg-$FFMPEG_VER" && rm .tools/ffmpeg.zip
fi
# Expose it under its normal name (relative link, so the folder can be moved without breaking it).
ln -sf "../../.tools/ffmpeg-$FFMPEG_VER/ffmpeg" .venv/bin/ffmpeg

# 5. The two sound models (too big for git), each checked against its SHA-256.
model() {   # file, address, SHA-256
  [ -f "$1" ] && return
  echo "→ Downloading $(basename "$1")..."
  curl -sSfL "$2" -o "$1.part"
  echo "$3  $1.part" | shasum -a 256 -c - >/dev/null || { echo "✗ checksum mismatch: $1"; rm -f "$1.part"; exit 1; }
  mv "$1.part" "$1"
}
# The genre model is published in an old format that PyTorch 2.16 refuses to open safely, and that could run code when
# opened. So the checked download is opened once, here, and saved in a format that holds weights only.
if [ ! -f models/genre/Cnn10.safetensors ]; then
  model .tools/Cnn10.pth "https://zenodo.org/records/3987831/files/Cnn10_mAP=0.380.pth?download=1" \
    5240bdc47444e331bbeb54fd741d2b3f933a4526e84b0c17bf3593df94b13962
  echo "5240bdc47444e331bbeb54fd741d2b3f933a4526e84b0c17bf3593df94b13962  .tools/Cnn10.pth" | shasum -a 256 -c - >/dev/null
  .venv/bin/python -c 'import torch; from safetensors.torch import save_file
w = torch.load(".tools/Cnn10.pth", map_location="cpu", weights_only=False)["model"]
save_file({k: v.clone().contiguous() for k, v in w.items()}, "models/genre/Cnn10.safetensors.part")'
  echo "762417a9acdf31d511c39f096eb87902dd7a39970601f1a65a69593b2f60953f  models/genre/Cnn10.safetensors.part" | shasum -a 256 -c - >/dev/null || { echo "✗ checksum mismatch: the converted genre model"; exit 1; }
  chmod 644 models/genre/Cnn10.safetensors.part      # it's saved for this account only: the app is for every account
  mv models/genre/Cnn10.safetensors.part models/genre/Cnn10.safetensors
fi
model models/htdemucs/955717e8.safetensors https://huggingface.co/adefossez/HTDemucs/resolve/main/955717e8.safetensors \
  d9fa14133cfcc034a6758923bb3a8ca9f8dfd0b582134643bbf83f72c17576dd

echo "✓ Setup complete. yt-dlp $(.venv/bin/python -m yt_dlp --version)"
