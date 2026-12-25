"""The menus and their shortcuts: one list, no clashes, and every command does something.

Run: .venv/bin/python -m unittest tests.test_commands
"""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp()).resolve()
os.environ.update(MD_DATA_DIR=str(TMP / "data"), DOWNLOAD_DIR=str(TMP / "music"),
                  SETTINGS_FILE=str(TMP / "settings.json"), C9_SERVICE="", MD_BIN_DIR=str(ROOT / ".venv" / "bin"))
(TMP / "data").mkdir()
import app  # noqa: E402
import commands  # noqa: E402

JS = (ROOT / "static" / "commands.js").read_text(encoding="utf-8")


class Commands(unittest.TestCase):
    def test_the_list(self):
        ids = [c[0] for _, items in commands.MENUS for c in items if c]
        self.assertEqual(len(ids), len(set(ids)))
        keys = [k for k in commands.current(None).values() if k]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertFalse(set(keys) & {commands.clean(k) for k in commands.RESERVED})
        self.assertEqual([k for k in commands.RESERVED if commands.clean(k) != k], [])

    def test_every_command_has_something_to_do(self):
        do = JS[JS.index("const DO = {"):JS.index("const can = ")]
        named = set(re.findall(r"(?:^|[{,])\s*(\w+): (?:\{|button|gp|show|wave|text|theme|report)", do, re.M))
        named |= {f"cue{p}" for p in "ABCDEFGH"}
        self.assertEqual(set(commands.COMMANDS) - named, set())
        self.assertEqual(named - set(commands.COMMANDS) - {"openRecent"}, {n for n in named if n in ("run", "can", "on")})

    def test_every_hint_names_a_command(self):
        page = (ROOT / "static" / "gridplayer.js").read_text(encoding="utf-8")
        hints = {i for tip in re.findall(r'data-tip="([^"]+)"', page) for i in re.findall(r"\{(\w+)\}", tip)}
        self.assertTrue(hints)
        self.assertEqual(hints - set(commands.COMMANDS), set())

    def test_damaged_settings_never_take_the_keys_away(self):
        for bad in ("x", [1], {"play": 5, "nope": "a", "snap": "cmd+q", "undo": "u", "find": "cmd+cmd+f", "bar1Here": "é"}):
            self.assertEqual(commands.current(bad), commands.current(None))
        self.assertEqual(commands.current({"history": "cmd+z"})["undo"], "cmd+z")      # a fixed one always wins
        self.assertEqual(commands.current({"history": "s"})["snap"], "")

    def test_changing(self):
        page = app.app.test_client()

        def post(**body):
            r = page.post("/api/shortcuts", json=body)
            return r.status_code, r.get_json()

        def key(cid):
            return next(c["key"] for c in page.get("/api/shortcuts").get_json()["commands"] if c["id"] == cid)
        self.assertEqual(post(id="history", key="shift+cmd+y")[0], 200)
        self.assertEqual(key("history"), "shift+cmd+y")
        self.assertEqual(post(id="history", key="s"), (409, {"taken": "Snap to Kick"}))
        self.assertEqual((key("history"), key("snap")), ("shift+cmd+y", "s"))
        self.assertEqual(post(id="history", key="s", replace=True)[0], 200)
        self.assertEqual((key("history"), key("snap")), ("s", ""))
        self.assertEqual(post(reset="snap"), (409, {"taken": "History"}))
        for body in ({"id": "play", "key": "cmd+q"}, {"id": "play", "key": "cmd+z"}, {"id": "undo", "key": "u"},
                     {"id": "nope", "key": "u"}, {"id": "play", "key": "?Dead"}, {"id": "play"}, {"reset": "nope"}, {"reset": ["x"]}):
            self.assertEqual(post(**body)[0], 400, body)
        self.assertEqual(post(id="play", key="")[0], 200)
        self.assertEqual(key("play"), "")
        self.assertEqual(post(reset="all")[0], 200)
        self.assertEqual(app.load_settings()["shortcuts"], {})

    def test_open_recent_only_opens_picked_folders(self):
        r = app.app.test_client().post("/api/grid/choose-folder", json={"path": str(TMP)})
        self.assertEqual(r.status_code, 404)

    def test_match_system(self):
        page = app.app.test_client()
        page.post("/api/settings", json={"theme": "auto"})
        self.assertEqual(app.theme_choice(), "auto")
        self.assertIn(app.theme_setting(), ("dark", "light"))
        self.assertIn('data-theme-choice="auto"', page.get("/").get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
