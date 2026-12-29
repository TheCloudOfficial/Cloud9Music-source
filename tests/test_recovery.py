"""After a full disk, an unplugged drive or a quit half way, the app carries on and leaves nothing half done.

Run: .venv/bin/python -m unittest tests.test_recovery
"""
import contextlib
import io
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

TMP = Path(tempfile.mkdtemp(prefix="c9-recovery-")).resolve()
os.environ.update(HOME=str(TMP), SETTINGS_FILE=str(TMP / "settings.json"), DOWNLOAD_DIR=str(TMP / "dl"),
                  MD_DATA_DIR=str(TMP), C9_SERVICE="",
                  MD_BIN_DIR=str(Path(__file__).resolve().parent.parent / ".venv" / "bin"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app  # noqa: E402
import downloader  # noqa: E402
import gridjobs  # noqa: E402
import setid  # noqa: E402
import stems  # noqa: E402

FULL = OSError(28, "No space left on device")


def until(ready, seconds: float = 5) -> bool:
    import time
    end = time.time() + seconds
    while not ready() and time.time() < end:
        time.sleep(0.01)
    return bool(ready())


class Quiet(unittest.TestCase):
    def setUp(self):
        self.log = io.StringIO()
        out = contextlib.redirect_stderr(self.log)
        out.__enter__()
        self.addCleanup(out.__exit__, None, None, None)


class FullDisk(Quiet):
    def test_splits_go_on_after_a_list_that_could_not_be_saved(self):
        with mock.patch.object(stems, "_run", lambda j: stems._set(j, status="done")):
            with mock.patch.object(Path, "write_text", side_effect=FULL):
                first = stems._new_job({"path": "a.mp3"}, "4", "wav")
                self.assertTrue(until(lambda: "wasn't saved" in self.log.getvalue()))
            second = stems._new_job({"path": "b.mp3"}, "4", "wav")
            self.assertTrue(until(lambda: second["status"] == "done"), "the second split stayed queued")
        self.assertEqual(first["status"], "done")

    def test_cloud_catch_survives_a_list_that_could_not_be_saved(self):
        with mock.patch.object(Path, "write_text", side_effect=FULL):
            setid._save()
        self.assertIn("wasn't saved", self.log.getvalue())

    def test_a_vague_failure_says_the_disk_is_full_only_when_it_is(self):
        for raw in ("Postprocessing: Conversion failed!", "unable to open database file"):
            for free, full in ((1_000_000, True), (50_000_000_000, False)):
                with self.subTest(raw, free=free), \
                        mock.patch.object(downloader.shutil, "disk_usage", return_value=mock.Mock(free=free)):
                    self.assertEqual(downloader.friendly_error(raw) == "The disk is full. Free up some space, then Retry.", full)

    def test_a_click_that_could_not_be_saved_says_why(self):
        page = app.app.test_client()
        with mock.patch.dict(app.app.config, PROPAGATE_EXCEPTIONS=False), \
                mock.patch.object(app, "save_settings", side_effect=FULL):
            r = page.post("/api/settings", json={"theme": "light"}, headers={"Origin": "http://localhost"})
        self.assertEqual(r.get_json()["error"], "The disk is full. Free up some space, then try again.")

    def test_an_analysis_says_why(self):
        batches = gridjobs.Batches(gridjobs.GridStore(TMP / "full.db"), workers=1)
        with mock.patch.object(batches, "_analyze", side_effect=sqlite3.OperationalError("database or disk is full")):
            b = batches.start("x", {}, [{"path": __file__, "title": "x"}], {"bpm_grid": True})
            self.assertTrue(until(lambda: b["status"] == "done"))
        self.assertEqual(b["items"][0]["error"], "Couldn't analyze: The disk is full. Free up some space, then try again.")


class HalfDone(Quiet):
    def setUp(self):
        super().setUp()
        self.root = stems.CTX["out_root"]
        self.addCleanup(lambda: __import__("shutil").rmtree(self.root, ignore_errors=True))
        self.job = {"id": "half", "src": {"path": __file__}, "mode": "4", "format": "wav", "status": "queued",
                    "title": "Low Tide", "artist": "A", "stems": {}}
        self.song = self.root / "A - Low Tide"
        part = np.zeros((2, 4410), "float32")
        fake = mock.patch.object(stems, "_separate", lambda j, p: dict.fromkeys(("drums", "bass", "other", "vocals"), part))
        fake.start()
        self.addCleanup(fake.stop)

    def names(self):
        return sorted(p.name for p in self.root.rglob("*")) if self.root.exists() else []

    def test_a_split_stopped_while_saving_leaves_nothing_and_the_next_try_has_the_plain_name(self):
        real, seen = stems._write, []

        def stop_at_the_third(arr, dest, fmt, meta):
            seen.append(self.names())
            if len(seen) == 3:
                raise RuntimeError("No space left on device")
            real(arr, dest, fmt, meta)
        with mock.patch.object(stems, "_write", stop_at_the_third), self.assertRaises(RuntimeError):
            stems._run(self.job)
        self.assertEqual((seen, self.names()), ([[], [], []], []))
        stems._run(self.job)                                   # what the failed try left in the work folder is gone too
        self.assertEqual(self.job["out_dir"], str(self.song))
        self.assertEqual(self.names(), ["A - Low Tide"] + [f"A - Low Tide ({s}).wav" for s in ("Bass", "Drums", "Melody", "Vocals")])
        self.assertTrue(all(Path(p).is_file() for p in self.job["stems"].values()))

    def test_splitting_a_song_again_keeps_the_first_stems(self):
        again = dict(self.job, id="again")
        stems._run(self.job)
        stems._run(again)
        self.assertEqual(again["out_dir"], str(self.song) + " (2)")
        self.assertTrue((self.song / "A - Low Tide (Vocals).wav").is_file())

    def test_a_full_drive_during_the_move_leaves_nothing(self):
        def half_copied(src, dst):
            Path(dst).mkdir()
            (Path(dst) / "half.wav").write_bytes(b"x")
            raise FULL
        with mock.patch.object(stems.shutil, "move", half_copied), self.assertRaises(OSError):
            stems._run(self.job)
        self.assertEqual(self.names(), [])


class Unplugged(Quiet):
    def test_a_set_whose_drive_goes_away_is_not_finished_and_goes_on_from_there(self):
        drive = TMP / "drive"
        drive.mkdir()
        song = drive / "set.mp3"
        song.write_bytes(b"x")
        job = {"id": "set", "src": {"path": str(song)}, "status": "queued", "title": "Set", "duration": 900, "entries": [],
               "windows": [], "tracklist": [], "created": 0}
        heard, first = [], []

        def clip(path, start):
            if len(heard) == 3 and not first:
                song.unlink()
                first.extend(heard)
            if not song.exists():
                return b""
            heard.append(start)
            return b"clip"
        with mock.patch.dict(setid.CTX["jobs"], {"set": job}), mock.patch.object(setid, "_clip_wav", clip), \
                mock.patch.object(setid, "GATE", setid.Pacer(per_min=600000)), mock.patch.object(setid, "_lookup_sources"), \
                mock.patch("shazamio.Shazam.recognize", mock.AsyncMock(return_value={})):
            setid._run("set")
            self.assertEqual((job["status"], job["error"]), ("error", setid.mediain.GONE))
            self.assertEqual(len(job["windows"]), 3)
            song.write_bytes(b"x")
            app.app.test_client().post("/api/setid/set/retry", json={}, headers={"Origin": "http://localhost"})
            self.assertTrue(until(lambda: job["status"] == "done"))
        self.assertFalse(set(first) & set(heard[3:]), "clips it had already heard were played again")

    def test_a_download_that_breaks_off_is_tried_again(self):
        self.assertTrue(downloader.is_network_hiccup("[download] Got error: 0 bytes read, 3571465 more expected. Giving up"))

    def test_a_song_whose_drive_goes_away_counts_as_not_found(self):
        song = TMP / "gone.mp3"
        song.write_bytes(b"x")

        def pulled(path, opts):
            song.unlink()
            raise FileNotFoundError(2, "No such file or directory", path)
        batches = gridjobs.Batches(gridjobs.GridStore(TMP / "g.db"), workers=1)
        with mock.patch.object(batches, "_analyze", pulled):
            b = batches.start("x", {}, [{"path": str(song), "title": "Gone"}], {"bpm_grid": True})
            self.assertTrue(until(lambda: b["status"] == "done"))
        self.assertEqual((b["items"][0]["status"], b["items"][0]["error"]),
                         ("missing", "The file isn't on this Mac or a connected drive."))


if __name__ == "__main__":
    unittest.main()
