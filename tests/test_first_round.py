"""The welcome, the help pages, what the app remembers, opened songs, and the Dock bar / "finished" notifications.

Run: .venv/bin/python -m unittest tests.test_first_round
"""
import html
import json
import os
import re
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp()).resolve()
os.environ.update(MD_DATA_DIR=str(TMP / "data"), DOWNLOAD_DIR=str(TMP / "music"),
                  SETTINGS_FILE=str(TMP / "settings.json"), C9_SERVICE="", MD_BIN_DIR=str(ROOT / ".venv" / "bin"))
(TMP / "data").mkdir()
import app  # noqa: E402
import macapp  # noqa: E402
import make_help  # noqa: E402


class FirstRound(unittest.TestCase):
    def setUp(self):
        app.save_settings({})
        self.c = app.app.test_client()

    def post(self, path, body):
        return self.c.post(path, json=body, headers={"Host": "127.0.0.1", "Origin": "http://127.0.0.1"})

    def tag(self):
        return re.search(r"<html[^>]*>", self.c.get("/", headers={"Host": "127.0.0.1"}).get_data(as_text=True)).group(0)

    def test_the_welcome_shows_once(self):
        self.assertIn("data-welcome", self.tag())
        self.post("/api/settings", {"welcomed": True})
        self.assertNotIn("data-welcome", self.tag())

    def test_no_welcome_for_someone_who_already_uses_it(self):
        song = app.DOWNLOAD_DIR / "song.mp3"
        song.write_bytes(b"x")
        self.addCleanup(song.unlink)
        self.assertNotIn("data-welcome", self.tag())

    def test_the_page_opens_when_the_downloads_folder_cannot_be_read(self):
        with mock.patch.object(app, "DOWNLOAD_DIR", TMP / "gone"):
            self.assertNotIn("data-welcome", self.tag())

    def test_closing_the_welcome_while_the_tab_changes_keeps_both(self):
        real = app.load_settings

        def slow():
            s = real()
            time.sleep(.02)                       # long enough for the other one to save in between
            return s
        with mock.patch.object(app, "load_settings", slow):
            for i in range(5):
                app.save_settings({})
                both = [threading.Thread(target=self.post, args=("/api/settings", b))
                        for b in ({"welcomed": True}, {"page": {"tab": "stems"}})]
                [t.start() for t in both]
                [t.join() for t in both]
                self.assertEqual((real().get("welcomed"), real().get("page")), (True, {"tab": "stems"}))

    def test_choices_come_back(self):
        folder = TMP / 'a "b" <c>'
        folder.mkdir(exist_ok=True)
        self.post("/api/settings", {"page": {"tab": "stems", "setFolder": str(folder), "odd": "x", "setView": 5}})
        self.post("/api/settings", {"page": {"setView": "journey"}})          # adds to the others
        page = json.loads(html.unescape(re.search(r'data-page="([^"]*)"', self.tag()).group(1)))
        self.assertEqual(page, {"tab": "stems", "setFolder": str(folder), "setView": "journey"})
        folder.rmdir()                                                        # a drive that isn't connected
        self.assertNotIn("setFolder", app.page_choices())

    def test_opened_songs(self):
        song, note = TMP / "one.wav", TMP / "note.txt"
        song.write_bytes(b"x")
        note.write_bytes(b"x")
        app.save_settings({"grid_options": {"write_tags": True}})
        with mock.patch.object(app.GRIDS, "start", return_value={"id": "b"}) as start, \
             mock.patch.object(app.GRIDS, "view", return_value={"id": "b"}):
            r = self.post("/api/grid/start", {"source": {"kind": "files", "paths": [str(song), str(note), str(song), 5]},
                                              "options": {"bpm_grid": True, "write_tags": True}})
        self.assertEqual(r.status_code, 200, r.get_json())
        name, _, items, options = start.call_args.args
        self.assertEqual((name, [i["path"] for i in items]), ("one", [str(song)]))
        self.assertFalse(options["write_tags"])                                       # the file is left alone
        self.assertTrue(app.load_settings()["grid_options"]["write_tags"])            # and so is your own choice
        r = self.post("/api/grid/start", {"source": {"kind": "files", "paths": [str(note)]}, "options": {"bpm_grid": True}})
        self.assertEqual(r.status_code, 400)
        self.assertIn("MP3", r.get_json()["error"])

    def test_the_dock_bar_and_the_notification(self):
        w = macapp.Watch()
        self.assertEqual(w.step({}, 0, 0), ([], None))
        self.assertEqual(w.step({"download": 2}, 2, 1), ([], 0.0))
        self.assertEqual(w.step({"download": 1}, 1, 20), ([], 0.5))
        self.assertEqual(w.step({"download": 3}, 3, 25), ([], 0.25))                  # 2 more: 1 of 4 done
        self.assertEqual(w.step({"stem split": 1}, 1, 40), (["download"], 0.75))
        self.assertEqual(w.step({}, 0, 45), ([], None))                               # 5 s of work: nothing to say
        self.assertEqual(w.step({"download": 1}, 1, 50), ([], 0.0))                   # starts over

    def test_every_kind_of_work_has_its_words(self):
        src = (ROOT / "app.py").read_text(encoding="utf-8")
        src = src[src.index("def running_work"):src.index("def work_left")]
        for kind in macapp.DONE:
            self.assertIn(f'"{kind}"', src)
        self.assertEqual(app.work_left(), 0)

    def test_a_long_library_sync_says_when_it_ends(self):
        w = macapp.Watch()
        with mock.patch.dict(app.synctab.CTX, {"job": {"status": "running", "kind": "preview"}}):
            self.assertEqual(app.work_left(), 1)
            self.assertEqual(w.step(app.running_work(), app.work_left(), 0), ([], 0.0))
        self.assertEqual(app.work_left(), 0)
        ended, bar = w.step(app.running_work(), app.work_left(), 40)
        self.assertEqual(([macapp.DONE[kind] for kind in ended], bar), (["The Sync tab has finished"], None))

    def test_the_help_pages(self):
        topics = re.findall(r': "([a-z-]+)"', re.search(r"const TOPIC = .*", (ROOT / "static/help.js").read_text()).group(0))
        topics.append("results-and-the-player")
        guide = (ROOT / "static/help.html").read_text(encoding="utf-8")
        for t in topics:
            self.assertIn(f'id="help-{t}"', guide)
        for name in ("help.html", "news.html"):
            page = (ROOT / "static" / name).read_text(encoding="utf-8")
            self.assertFalse(set(re.findall(r"<(\w+)", page)) - make_help.KEEP)
            self.assertEqual(self.c.get(f"/static/{name}", headers={"Host": "127.0.0.1"}).status_code, 200)

    def test_only_plain_words_get_into_the_help(self):
        out = make_help.clean('<h2 id="a&quot;b" onclick="x()">T</h2><p>1 &lt; 2 <a href="javascript:x()">link</a></p><script>bad()</script>')
        self.assertEqual(out, '<h2 id="help-a&quot;b">T</h2><p>1 &lt; 2 link</p>\n')


if __name__ == "__main__":
    unittest.main()
