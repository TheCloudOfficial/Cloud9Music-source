"""Show-in-Finder endpoints only touch paths the app made, and never launch an app.

Run: .venv/bin/python -m unittest tests.test_open_paths
"""
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from flask import Flask

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import downloader  # noqa: E402
import history  # noqa: E402


class OpenPaths(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp()).resolve()
        self.dl = self.dir / "Cloud9Music"
        (self.dl / "2026-11-28").mkdir(parents=True)
        (self.dir / "Evil.app").mkdir()
        downloader.DOWNLOAD_DIR = self.dl
        history.CTX.update(db=self.dir / "history.db", lock=threading.Lock(), store=None, download_dir=self.dl,
                           sets_dir=self.dl / "Sets", stems=lambda: [])
        with history._db() as db:
            db.execute("CREATE TABLE events (key TEXT PRIMARY KEY, kind TEXT, ts REAL, day TEXT, title TEXT, "
                       "subtitle TEXT, data TEXT)")
        app = Flask(__name__)
        app.register_blueprint(downloader.bp)
        app.register_blueprint(history.bp)
        self.client = app.test_client()

    def post(self, url, path):
        with mock.patch("subprocess.run") as run, mock.patch("subprocess.Popen") as popen:
            r = self.client.post(url, json={"path": path})
        calls = [c.args[0] for c in run.call_args_list + popen.call_args_list]
        return r.status_code, calls

    def test_open_refuses_dot_dot_out_of_the_download_folder(self):
        code, calls = self.post("/api/open", f"{self.dl}/../Evil.app")
        self.assertEqual((code, calls), (400, []))

    def test_open_still_opens_a_day_folder(self):
        code, calls = self.post("/api/open", str(self.dl / "2026-11-28"))
        self.assertEqual((code, calls), (200, [["open", str(self.dl / "2026-11-28")]]))

    def test_reveal_needs_the_whole_recorded_path(self):
        history._put("dl:a", "downloads", 1e9, "a", "", {"file": str(self.dl / "2026-11-28" / "a.mp3")})
        code, calls = self.post("/api/history/reveal", str(self.dl))   # only a prefix of a recorded path
        self.assertEqual((code, calls), (404, []))

    def test_reveal_shows_a_recorded_bundle_in_finder_without_launching_it(self):
        history._put("dl:b", "downloads", 1e9, str(self.dir / "Evil.app"), "", {"title": str(self.dir / "Evil.app")})
        code, calls = self.post("/api/history/reveal", str(self.dir / "Evil.app"))
        self.assertEqual((code, calls), (200, [["open", "-R", str(self.dir / "Evil.app")]]))

    def test_a_stems_folder_that_is_really_an_app_is_never_opened(self):
        """A restored list can name any folder; only ones in the Stems folder are opened."""
        import stems
        good, evil = self.dl / "Stems" / "Song", self.dir / "Evil.app"
        good.mkdir(parents=True)
        jobs = {n: {"id": n, "status": "done", "out_dir": str(p)} for n, p in (("a", good), ("b", evil))}
        with mock.patch.dict(history.CTX, stems=lambda: jobs.values()), \
                mock.patch.dict(stems.CTX, jobs=jobs, out_root=self.dl / "Stems"), Flask(__name__).app_context(), \
                mock.patch("subprocess.run") as run:
            self.client.post("/api/history/reveal", json={"path": str(good)})
            self.client.post("/api/history/reveal", json={"path": str(evil)})
            stems.api_reveal("a"), stems.api_reveal("b")
        self.assertEqual([c.args[0] for c in run.call_args_list],
                         [["open", str(good)], ["open", str(good)], ["open", str(self.dl / "Stems")]])


if __name__ == "__main__":
    unittest.main()
