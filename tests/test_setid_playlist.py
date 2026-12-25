"""A Cloud Catch playlist keeps each song to its own two lines, whatever its title holds.
Run: .venv/bin/python -m unittest tests.test_setid_playlist
"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from flask import Flask  # noqa: E402

import setid  # noqa: E402


class Playlist(unittest.TestCase):
    def test_a_title_cannot_add_lines(self):
        with tempfile.TemporaryDirectory() as d:
            app = Flask(__name__)
            app.register_blueprint(setid.bp)
            entry = {"artist": "DJ", "title": "Song\n/etc/passwd\r\nhttp://x", "have": [
                {"on_disk": True, "other_version": False, "path": "/Music/bad\n/etc/passwd.mp3"},
                {"on_disk": True, "other_version": False, "path": "/Music/song.mp3"}]}
            with mock.patch.dict(setid.CTX, {"sets_dir": Path(d), "jobs": {"j": {"title": "Set", "entries": [entry]}}}), \
                    mock.patch.object(setid.subprocess, "run"):
                path = app.test_client().post("/api/setid/j/playlist").get_json()["path"]
            self.assertEqual(Path(path).read_text().splitlines(),
                             ["#EXTM3U", "#EXTINF:-1,DJ - Song /etc/passwd http://x", "/Music/song.mp3"])


if __name__ == "__main__":
    unittest.main()
