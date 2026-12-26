"""Folders macOS keeps from the app (Don't Allow, or Files and Folders switched off): it opens and works without them.

Run: .venv/bin/python -m unittest tests.test_blocked_folders
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import serato  # noqa: E402


class Blocked(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="c9-blocked-")).resolve()
        self.shut = self.tmp / "Volumes" / "A shut drive"
        (self.shut / "_Serato_").mkdir(parents=True)
        (self.shut / "Songs").mkdir()
        self.shut.chmod(0)
        self.addCleanup(self.shut.chmod, 0o700)

    def test_a_blocked_drive_does_not_hide_the_others(self):
        (self.tmp / "Volumes" / "B open drive" / "_Serato_").mkdir(parents=True)
        with mock.patch.object(serato, "MAIN", self.tmp / "none"), \
                mock.patch.object(serato, "Path", lambda p: self.tmp / "Volumes" if p == "/Volumes" else Path(p)):
            self.assertEqual([p.parent.name for p in serato.libraries()], ["B open drive"])

    def run_app(self, code: str) -> str:
        """Runs `code` with the app's download folder, and a folder picked before, on the shut drive."""
        (self.tmp / "data").mkdir()
        (self.tmp / "settings.json").write_text(json.dumps({"grid_folders": [str(self.shut / "Songs")]}))
        env = dict(os.environ, SETTINGS_FILE=str(self.tmp / "settings.json"), DOWNLOAD_DIR=str(self.shut / "Cloud9Music"),
                   MD_DATA_DIR=str(self.tmp / "data"), HOME=str(self.tmp), C9_SERVICE="")
        r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        return r.stdout

    def test_the_app_opens_when_downloads_is_not_allowed(self):
        self.assertIn("[200, 200, 200, 200, 200]", self.run_app(
            "import app; c = app.app.test_client(); "
            "print([c.get(u).status_code for u in ('/', '/api/status', '/api/music', '/api/grid/sources', '/locked')])"))

    def test_the_page_is_told_when_downloads_is_not_allowed(self):
        self.assertIn("blocked True", self.run_app("import app; print('blocked', app.settings_payload()['downloads_blocked'])"))

    def test_the_page_is_not_told_when_downloads_is_fine(self):
        self.shut.chmod(0o700)
        self.assertIn("blocked False", self.run_app("import app; print('blocked', app.settings_payload()['downloads_blocked'])"))

    def test_a_song_that_cannot_be_saved_fails_instead_of_waiting_forever(self):
        code = ("import app, downloader as d\n"
                "d.jobs['j'] = {'id': 'j', 'tracks': [], 'status': 'downloading', 'format': 'mp3', 'created': 0}\n"
                "t = d.new_track('j', 'Low Tide', 'https://example.com/a', d.session_folder())\n"
                "d.download_track(t['id'], 'mp3'); print('status', t['status'], d.jobs['j']['status'])")
        self.assertIn("status error error", self.run_app(code))


if __name__ == "__main__":
    unittest.main()
