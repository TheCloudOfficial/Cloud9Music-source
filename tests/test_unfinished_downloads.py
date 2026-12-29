"""A song shows up in its folder only when it's finished, so the app never analyzes one that's still downloading.

Run: .venv/bin/python -m unittest tests.test_unfinished_downloads
"""
import functools
import http.server
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp(prefix="c9-unfinished-")).resolve()
os.environ.update(HOME=str(TMP), MD_DATA_DIR=str(TMP / "data"), DOWNLOAD_DIR=str(TMP / "music"),
                  SETTINGS_FILE=str(TMP / "settings.json"), C9_SERVICE="", MD_BIN_DIR=str(ROOT / ".venv" / "bin"))
(TMP / "data" / "downloading" / "old").mkdir(parents=True)       # as if the app quit during a download
import app  # noqa: E402
import downloader as d  # noqa: E402


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


class Unfinished(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        site = TMP / "site"
        site.mkdir()
        subprocess.run([ROOT / ".venv/bin/ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=2", site / "Low Tide.m4a"], check=True)
        cls.web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(site)))
        threading.Thread(target=cls.web.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.web.server_port}/Low%20Tide.m4a"

    @classmethod
    def tearDownClass(cls):
        cls.web.shutdown()
        cls.web.server_close()

    def get(self, fmt, folder, cancel_at=None):
        """Downloads the song; returns its track and every song file the folder held at any step before it was done."""
        seen, real = set(), app.new_ydl
        d.jobs["j"] = {"id": "j", "tracks": [], "status": "downloading", "format": fmt, "created": 0, "title": "", "url": ""}
        t = d.new_track("j", self.url, "Low Tide", TMP / "music" / folder)

        def look(step):
            if step.get("postprocessor") != "MoveFiles" or step["status"] != "finished":
                seen.update(p.name for p in (TMP / "music").rglob("*") if p.is_file() and folder in p.parts)
            if cancel_at and step.get("postprocessor") == cancel_at:
                t["cancel"] = True
                raise d.DownloadCancelled("Cancelled")

        def ydl(opts):
            hooks = {k: [*opts.get(k, []), look] for k in ("progress_hooks", "postprocessor_hooks")}
            return real(opts | hooks)
        # the song comes from this Mac, an address the app itself refuses (test_inbound.py)
        with mock.patch.object(app, "EXTRACTORS", ["default"]), mock.patch.object(d, "new_ydl", ydl), \
                mock.patch.object(d, "ensure_analyzed"), mock.patch.object(d.lyrics, "queue"):
            d.download_track(t["id"], fmt)
        return t, seen

    def test_only_the_finished_song_reaches_the_folder(self):
        for fmt, name in (("mp3", "Low Tide.mp3"), ("original", "Low Tide.m4a")):
            t, seen = self.get(fmt, fmt)
            self.assertEqual((t["status"], t["error"]), ("done", None))
            self.assertEqual(seen, set())
            self.assertEqual(t["file"], str(TMP / "music" / fmt / name))
            self.assertEqual([p.name for p in (TMP / "music" / fmt).iterdir()], [name])
            for p in (TMP / "music" / fmt).iterdir():
                p.unlink()                                             # or the next one counts as already downloaded
        self.assertEqual(list(d.WORK_DIR.iterdir()), [])               # nothing left over, from before the start either

    def test_a_cancelled_song_leaves_nothing_behind(self):
        t, seen = self.get("mp3", "cancelled", cancel_at="ExtractAudio")
        self.assertEqual((t["status"], seen), ("cancelled", set()))
        self.assertFalse((TMP / "music" / "cancelled").exists())
        self.assertEqual(list(d.WORK_DIR.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
