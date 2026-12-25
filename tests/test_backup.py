"""Back up and restore: everything comes back, a restore can be undone or cut short, and a bad file changes nothing.

Run: .venv/bin/python -m unittest tests.test_backup
"""
import json
import os
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
TMP = Path(tempfile.mkdtemp()).resolve()
os.environ.update(MD_DATA_DIR=str(TMP / "data"), DOWNLOAD_DIR=str(TMP / "music"), SETTINGS_FILE=str(TMP / "data/settings.json"),
                  C9_SERVICE="", MD_BIN_DIR=str(Path(__file__).resolve().parent.parent / ".venv/bin"))
(TMP / "data").mkdir()
import app  # noqa: E402
import backup  # noqa: E402

V = "1.0.1"


class Backup(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.data, self.zip = self.root / "data", self.root / "b.zip"
        self.data.mkdir()
        self.settings = self.data / "settings.json"
        self.write("old")
        (self.data / "sent-hotcues.json").write_text('"library"')
        for p in (mock.patch("builtins.print"), mock.patch.object(backup, "note", "")):
            p.start()
            self.addCleanup(p.stop)

    def write(self, word):
        for db, table in backup.DBS.items():
            c = sqlite3.connect(self.data / db)
            c.executescript(f"CREATE TABLE IF NOT EXISTS {table} (v); DELETE FROM {table}; INSERT INTO {table} VALUES ('{word}')")
            c.close()
        self.settings.write_text(json.dumps({"v": word}))
        (self.data / "setid.json").write_text(json.dumps([{"id": "0123456789", "title": word}]))

    def now(self):
        out = {json.loads(self.settings.read_text())["v"], json.loads((self.data / "setid.json").read_text())[0]["title"]}
        for db, table in backup.DBS.items():
            c = sqlite3.connect(self.data / db)
            out.add(c.execute(f"SELECT v FROM {table}").fetchone()[0])
            c.close()
        return out

    def make(self):
        backup.make(self.zip, self.data, self.settings, V)

    def apply(self):
        backup.apply(self.data, self.settings)

    def test_restore_undo_and_undo_that(self):
        self.make()
        self.write("new")
        (self.data / "stems.json").write_text("[1]")                  # wasn't there when the backup was made
        got = backup.read(self.zip, self.data, V)
        self.assertEqual((got["songs"], got["grids"]), (1, 1))
        self.apply()
        self.assertEqual(self.now(), {"new"}, "nothing happens before confirm")
        backup.read(self.zip, self.data, V)
        backup.confirm(self.data)
        self.assertEqual(self.now(), {"new"}, "nothing happens before the next start")
        self.apply()
        self.assertEqual(self.now(), {"old"})
        self.assertFalse((self.data / "stems.json").exists())
        self.assertIn("restored", backup.note)
        for word, stems in (("new", True), ("old", False)):
            self.assertTrue(backup.before(self.data))
            backup.confirm(self.data, undo=True)
            self.apply()
            self.assertEqual((self.now(), (self.data / "stems.json").exists()), ({word}, stems))
        self.assertEqual((self.data / "sent-hotcues.json").read_text(), '"library"', "lists about the libraries stay")

    def test_cut_short_at_every_step_it_still_finishes(self):
        real = Path.replace
        for stop in range(1, 11):
            self.write("old")
            self.make()
            self.write("new")
            backup.read(self.zip, self.data, V)
            backup.confirm(self.data)
            left = [stop]

            def dies(p, to):
                left[0] -= 1
                if left[0] == 0:
                    raise KeyboardInterrupt                         # the power goes, not an error the code can catch
                return real(p, to)
            with mock.patch.object(Path, "replace", dies):
                try:
                    self.apply()
                except KeyboardInterrupt:
                    pass
            self.apply()
            self.assertEqual(self.now(), {"old"}, stop)
            backup.confirm(self.data, undo=True)
            self.apply()
            self.assertEqual(self.now(), {"new"}, f"undo after {stop}")

    def test_a_second_restore_never_loses_the_originals(self):
        self.make()
        self.write("new")
        backup.read(self.zip, self.data, V)
        backup.confirm(self.data)
        self.apply()
        backup.confirm(self.data, undo=True)                          # then "Keep Working", and another backup is picked
        backup.read(self.zip, self.data, V)
        with self.assertRaises(backup.BackupError):
            backup.confirm(self.data)
        self.apply()
        self.assertEqual(self.now(), {"new"})
        backup.read(self.zip, self.data, V)                           # a restore that stopped halfway, and the app is used
        backup.confirm(self.data)
        real, left = Path.replace, [3]

        def full(p, to):
            left[0] -= 1
            if left[0] < 0:
                raise OSError("no room")
            return real(p, to)
        with mock.patch.object(Path, "replace", full):
            self.apply()
        self.assertIn("isn't finished", backup.note)
        backup.read(self.zip, self.data, V)
        with self.assertRaises(backup.BackupError):
            backup.confirm(self.data)
        self.apply()
        backup.confirm(self.data, undo=True)
        self.apply()
        self.assertEqual(self.now(), {"new"})

    def test_cleaning_up_cut_short_keeps_the_originals(self):
        self.make()
        self.write("new")
        backup.read(self.zip, self.data, V)
        backup.confirm(self.data)

        def half(folder, **_):                                        # stops after the first file it deletes
            (folder / "started").unlink(missing_ok=True)
        with mock.patch.object(backup.shutil, "rmtree", half):
            self.apply()
        self.apply()
        backup.confirm(self.data, undo=True)
        self.apply()
        self.assertEqual(self.now(), {"new"})

    def test_odd_saved_speed_limits_never_stop_the_app(self):
        import pacing
        for odd in (5, "x", [1], {"youtube": 5}, {"youtube": {"per_min": "x"}}, {"youtube": {"per_min": [1], "at": {}}}):
            pacing.load(odd)

    def test_a_backup_that_fails_keeps_the_last_one(self):
        self.make()
        good = self.zip.read_bytes()
        with mock.patch.object(zipfile.ZipFile, "write", side_effect=OSError("disk full")), self.assertRaises(backup.BackupError):
            self.make()
        self.assertEqual(self.zip.read_bytes(), good)
        self.assertEqual([p.name for p in self.root.iterdir() if p.name.endswith(".part")] + list(self.data.glob("backup-tmp-*")), [])

    def test_bad_files_are_refused_and_change_nothing(self):
        self.make()
        with zipfile.ZipFile(self.zip) as z:
            good = {n: z.read(n) for n in z.namelist()}
        info = json.loads(good[backup.INFO])
        trap = self.root / "trap.db"
        c = sqlite3.connect(trap)
        c.executescript("CREATE TABLE tracks (v); CREATE TRIGGER t AFTER INSERT ON tracks BEGIN DELETE FROM tracks; END")
        c.close()
        bad = {
            "a path that climbs out": good | {"../evil": b"x", backup.INFO: json.dumps(info | {"files": [*info["files"], "../evil"]})},
            "a file it doesn't list": good | {"extra": b"x"},
            "newer": good | {backup.INFO: json.dumps(info | {"version": "9.0"})},
            "no list": {k: v for k, v in good.items() if k != backup.INFO},
            "a trigger in the database": good | {"cloud9.db": trap.read_bytes()},
            "not a database": good | {"grids.db": b"nonsense" * 500},
            "cut-off database": good | {"history.db": good["history.db"][:5000]},
            "settings that aren't": good | {"settings.json": b"[1]"},
            "a job whose folder is your music": good | {"setid.json": json.dumps([{"id": str(self.root), "status": "queued"}])},
            "a job whose folder is the app's own": good | {"setid.json": b'[{"id": ".."}]'},
            "odd date": good | {backup.INFO: json.dumps(info | {"made": 1e300})},
        }
        for why, files in bad.items():
            with zipfile.ZipFile(self.zip, "w") as z:
                for n, b in files.items():
                    z.writestr(n, b)
            with self.subTest(why), self.assertRaises(backup.BackupError):
                backup.read(self.zip, self.data, V)
            with self.assertRaises(backup.BackupError):
                backup.confirm(self.data)
        for junk in (b"", b"PK\x03\x04 not really"):
            self.zip.write_bytes(junk)
            with self.assertRaises(backup.BackupError):
                backup.read(self.zip, self.data, V)
        self.apply()
        self.assertEqual(self.now(), {"old"})
        self.assertFalse((self.root / "evil").exists())

    def test_the_page_can_do_all_of_it(self):
        c, dest = app.app.test_client(), TMP / "My backup"
        app.save_settings({"theme": "light"})
        with mock.patch.object(app, "_pick", return_value=""):
            self.assertTrue(c.post("/api/backup", json={}).get_json()["cancelled"])
            self.assertTrue(c.post("/api/restore/choose", json={}).get_json()["cancelled"])
        with mock.patch.object(app, "_pick", return_value=str(dest)):
            self.assertEqual(c.post("/api/backup", json={}).get_json()["name"], "My backup.zip")
            self.assertEqual(c.post("/api/backup", json={}).status_code, 400, "adding .zip never replaces a file unasked")
        self.assertEqual(c.post("/api/restore", json={}).status_code, 400)
        with mock.patch.object(app, "_pick", return_value=str(dest) + ".zip"):
            self.assertIn("made", c.post("/api/restore/choose", json={}).get_json())
        self.assertTrue(c.post("/api/restore", json={}).get_json()["ok"])
        self.assertTrue((TMP / "data/restore-next").is_dir())


if __name__ == "__main__":
    unittest.main()
