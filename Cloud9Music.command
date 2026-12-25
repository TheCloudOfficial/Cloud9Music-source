#!/bin/bash
# Double-click this file in Finder to start the app. Close this window to quit.
cd "$(dirname "$0")"
PORT="${PORT:-5320}"

# First run, or if something is missing: install everything.
if ! .venv/bin/python -c "import yt_dlp, flask, imageio_ffmpeg" 2>/dev/null || [ ! -e .venv/bin/ffmpeg ] || [ ! -x .tools/bin/uv ]; then
  ./setup.sh || { echo "Setup failed. See the messages above."; read -r; exit 1; }
else
  # Keep yt-dlp current on every launch (quick; skipped if offline).
  .tools/bin/uv pip install --python .venv/bin/python -q -U "yt-dlp[default]" 2>/dev/null || true
fi

# Already running? Just open the page.
if curl -s -o /dev/null "http://127.0.0.1:$PORT/api/status"; then
  open "http://127.0.0.1:$PORT"; exit 0
fi

( sleep 1.5; open "http://127.0.0.1:$PORT" ) &
exec .venv/bin/python app.py
