# Cloud9Music

A free Mac app for DJs. It downloads and tags music, works out BPM, key, energy, beat grids, phrases and hot cues, builds sets, splits songs into stems, and works with rekordbox and Serato libraries.

This page has the source code of the app, one tag per version. Only download what you have the right to.

## What it needs

- A Mac with Apple silicon
- macOS 15 or newer (the audio analysis library is only built for macOS 15 and up)

## Build it

```bash
./build_app.sh
```

This makes `dist/Cloud9Music.app`. It first runs `./setup.sh`, which puts everything it needs in this folder: Python 3.12, the exact package versions in `requirements.txt`, ffmpeg and two sound models. Each download is checked against its SHA-256. Keep the folder out of iCloud Drive: iCloud adds copies of files while a build runs.

To run it without building:

```bash
./setup.sh && PORT=5320 .venv/bin/python app.py
```

Then open http://127.0.0.1:5320.

To run the tests:

```bash
.venv/bin/python -m unittest discover tests
```

To change how the app reads or writes rekordbox and Serato libraries, start with the code map in [AGENTS.md](AGENTS.md).

Bug reports and feedback sent from the app go to the Cloud9Music team. In your own version, set `C9_SERVICE=""` to turn that off, or point it at a service of your own.

## License

Copyright © 2026 TheCloudOfficial. Cloud9Music is free software under the [GNU Affero General Public License, version 3](LICENSE). It comes with no warranty.

It includes parts by other people under their own licenses. The app lists them under **Help > Acknowledgements**; the texts are in `licenses/` and `static/licenses.html`. The source code of the GPL, LGPL and AGPL parts is covered in [SOURCES.md](SOURCES.md). The stem separation model (htdemucs) has no clear license, and its author says it's for scientific use.

rekordbox, Serato, YouTube, SoundCloud, Spotify, Apple Music, Shazam and other names belong to their owners. Cloud9Music isn't made or endorsed by any of them.
