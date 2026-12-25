"""History's path fixes: a renamed day folder moves only its own entries; a replaced file's old entry is dropped.

Run: .venv/bin/python -m unittest tests.test_history
"""
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import history  # noqa: E402


class HistoryPaths(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        history.CTX.update(db=self.dir / "history.db", lock=threading.Lock(), store=None,
                           download_dir=self.dir, sets_dir=self.dir / "Sets")
        with history._db() as db:
            db.execute("CREATE TABLE events (key TEXT PRIMARY KEY, kind TEXT, ts REAL, day TEXT, title TEXT, "
                       "subtitle TEXT, data TEXT)")
            db.execute("CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT)")
            db.execute("INSERT INTO meta VALUES ('backfilled', '1')")

    def files(self):
        with history._db() as db:
            return {r["key"]: json.loads(r["data"])["file"] for r in db.execute("SELECT key, data FROM events")}

    def test_rename_moves_only_that_folder(self):
        day, day2 = str(self.dir / "2026-11-12"), str(self.dir / "2026-11-12 (2)")
        history._put("dl:a", "downloads", 1e9, "a", "", {"file": day + "/a.mp3"})
        history._put("dl:b", "downloads", 1e9, "b", "", {"file": day2 + "/b.mp3"})
        history.move_folder(day, day + " · House")
        self.assertEqual(self.files(), {"dl:a": day + " · House/a.mp3", "dl:b": day2 + "/b.mp3"})

    def test_replaced_file_entry_is_dropped(self):
        (self.dir / "x.mp3").write_bytes(b"")              # x.m4a was replaced by x.mp3; y.m4a is simply gone
        history._put("old:x", "downloads", 1e9, "x", "", {"file": str(self.dir / "x.m4a")})
        history._put("old:y", "downloads", 1e9, "y", "", {"file": str(self.dir / "y.m4a")})
        history._put("old:z", "downloads", 1e9, "z", "", {"file": str(self.dir / "x.mp3")})
        history._backfill()
        self.assertEqual(set(self.files()), {"old:y", "old:z"})


if __name__ == "__main__":
    unittest.main()
