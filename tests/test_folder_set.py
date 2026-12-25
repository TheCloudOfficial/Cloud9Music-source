"""A set from a folder: one that's still being analyzed is waited for, and isn't put in History.

Run: .venv/bin/python -m unittest tests.test_folder_set
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TMP = Path(tempfile.mkdtemp(prefix="c9-folder-"))
os.environ.update(SETTINGS_FILE=str(TMP / "settings.json"), DOWNLOAD_DIR=str(TMP / "dl"), MD_DATA_DIR=str(TMP / "data"),
                  C9_SERVICE="")
(TMP / "data").mkdir()
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app  # noqa: E402

SONG = {"title": "S", "artist": "A", "bpm": 124.0, "duration": 300, "camelot": "8A", "energy": 6.0, "genre": "House",
        "status": "ready"}


class FolderSet(unittest.TestCase):
    def build(self, rows, **more):
        with mock.patch.object(app.ANALYZER, "scan", return_value=rows), \
                mock.patch.object(app.history, "record_set", return_value="set:1") as kept:
            r = app.app.test_client().post("/api/sets/build", json={"folder": str(TMP), "set_type": "peak", **more})
        self.assertEqual(r.status_code, 200)
        return r.get_json(), kept.called

    def test_a_new_folder_says_how_many_songs_are_left(self):
        rows = [{"path": str(TMP / f"{i}.mp3"), "title": str(i), "status": "analyzing"} for i in range(3)]
        out, kept = self.build(rows)
        self.assertEqual((out["tracks"], out["folder"]["analyzing"], out["folder"]["failed"]), ([], 3, 0))
        self.assertFalse(kept)

    def test_songs_that_cannot_be_read_are_counted(self):
        out, kept = self.build([dict(SONG, path=str(TMP / "a.mp3")), {"path": str(TMP / "b.mp3"), "status": "error"}])
        self.assertEqual((len(out["tracks"]), out["folder"]["failed"], out["folder"]["songs"]), (1, 1, 2))
        self.assertEqual(out["tracks"][0]["why"], ["From your folder"])
        self.assertTrue(kept)

    def test_songs_your_choices_leave_out_are_counted(self):
        rows = [dict(SONG, path=str(TMP / f"{k}.mp3"), title=k, camelot=k) for k in ("8A", "9A", "3B")]
        self.assertEqual(self.build(rows)[0]["folder"]["left_out"], 0)
        self.assertEqual(self.build(rows, exclude_keys=["3B"])[0]["folder"]["left_out"], 1)
        self.assertEqual(self.build(rows, exclude=["d:" + rows[0]["path"]])[0]["folder"]["left_out"], 0)   # you removed it


if __name__ == "__main__":
    unittest.main()
