"""Closing and quitting: what counts as running work, and never quitting while files or a DJ library are being changed.

Run: .venv/bin/python -m unittest tests.test_running_work
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp()).resolve()
os.environ.update(MD_DATA_DIR=str(TMP / "data"), DOWNLOAD_DIR=str(TMP / "music"),
                  SETTINGS_FILE=str(TMP / "settings.json"), C9_SERVICE="", MD_BIN_DIR=str(ROOT / ".venv" / "bin"))
(TMP / "data").mkdir()
import app  # noqa: E402
import macapp  # noqa: E402


class RunningWork(unittest.TestCase):
    def test_counts_what_is_still_going(self):
        self.assertEqual(app.running_work(), {})
        batch = {"status": "running", "items": [{"status": s} for s in ("queued", "analyzing", "done", "error")]}
        with mock.patch.dict(app.stems.CTX["jobs"], {"a": {"status": "working"}, "b": {"status": "done"}}), \
             mock.patch.dict(app.setid.CTX["jobs"], {"a": {"status": "queued"}}), \
             mock.patch.dict(app.downloader.tracks, {"t": {"status": "converting"}, "u": {"status": "locked"}}), \
             mock.patch.dict(app.GRIDS.batches, {"g": batch}):
            self.assertEqual(app.running_work(), {"download": 1, "song analysis": 2, "stem split": 1, "set scan": 1})
        self.assertEqual(app.running_work(), {})

    def test_app_analysis_only_counts_in_the_background(self):
        with mock.patch.object(app.ANALYZER, "pending", {"x"}):
            self.assertEqual(app.running_work(), {})
            self.assertEqual(app.running_work(background=True), {"other": 1})

    def test_writing_lasts_as_long_as_the_request(self):
        seen = []
        with mock.patch.object(app.serato, "undo", side_effect=lambda *a: seen.append(app.writing()) or {}):
            app.app.test_client().post("/api/grid/serato/undo", json={})
        self.assertEqual((seen, app.writing()), ([True], False))

    def test_in_words(self):
        self.assertEqual(macapp.in_words({"download": 2, "stem split": 1}), "2 downloads and 1 stem split")
        self.assertEqual(macapp.in_words({"download": 1, "set scan": 2, "stem split": 1}), "1 download, 2 set scans and 1 stem split")
        self.assertEqual(macapp.in_words({"song analysis": 2}), "2 song analyses")


class MayQuit(unittest.TestCase):
    def ask(self, writing, work, answer):
        with mock.patch.object(macapp, "ask", return_value=answer) as asked:
            return macapp.may_quit(SimpleNamespace(writing=lambda: writing, running_work=lambda: work)), asked.call_count

    def test_quit(self):
        self.assertEqual(self.ask(False, {}, 0), (True, 0))                    # nothing running: no question
        self.assertEqual(self.ask(False, {"download": 1}, 0), (False, 1))      # Keep Working is the default
        self.assertEqual(self.ask(False, {"download": 1}, 1), (True, 1))
        self.assertEqual(self.ask(True, {}, 1), (False, 1))                    # never halfway through a write


class MenuKeys(unittest.TestCase):
    def test_plain_keys_belong_to_the_page_but_return_picks_a_menu_item(self):
        cmd = 1 << 20
        for code, flags, key, dropped in ((1, 0, "s", True), (49, 0, " ", True), (43, 1 << 17, ",", True), (1, cmd, "s", False),
                                          (36, 0, "s", False), (76, 0, "", False), (49, 0, "", False)):
            self.assertEqual(macapp._left_by_the_page(code, flags, key), dropped, (code, flags, key))


if __name__ == "__main__":
    unittest.main()
