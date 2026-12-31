"""Sending a crate to Serato DJ: the crate, the library entries, the crate order, no duplicates, and Undo.

Run: .venv/bin/python -m unittest tests.test_serato
"""
import os
import struct
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import serato  # noqa: E402


def song(path: Path) -> Path:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(44100)
        w.writeframes(b"\0\0" * 44100)
    return path


class SendCrate(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.main = self.tmp / "_Serato_"
        (self.main / "Subcrates").mkdir(parents=True)
        self.a, self.b = song(self.tmp / "a.wav"), song(self.tmp / "b.wav")
        known = serato._track(str(self.a), serato.library_for(str(self.a))[1], {"title": "A, already in Serato"})
        (self.main / "database V2").write_bytes(serato._rec("vrsn", serato._txt(serato.DB_HEADER)) + known)
        self.before = (self.main / "database V2").read_bytes()
        self.data = self.tmp / "appdata"
        patches = [mock.patch.object(serato, "MAIN", self.main), mock.patch.object(serato, "running", lambda: False)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_crate_library_order_and_undo(self):
        songs = [{"path": str(self.a), "title": "A"}, {"path": str(self.b), "title": "B", "bpm": 128, "key": "Am"},
                 {"path": str(self.tmp / "gone.mp3"), "title": "Gone"}]
        rep = serato.send_crate("Coba Round 2", songs, self.data)
        self.assertEqual((rep["songs"], rep["added"], rep["missing"]), (2, 1, ["Gone"]))
        crate = (self.main / "Subcrates" / "Cloud9Music%%Coba Round 2.crate").read_bytes()
        self.assertEqual(serato.crate_tracks(crate), [serato.library_for(str(self.a))[1], serato.library_for(str(self.b))[1]])
        self.assertTrue((self.main / "Subcrates" / "Cloud9Music.crate").exists())
        lib = (self.main / "database V2").read_bytes()
        self.assertEqual(len(serato.library_paths(lib)), 2)                      # B added, A not doubled
        order = (self.main / "neworder.pref").read_bytes().decode("utf-16-be")
        self.assertIn("[crate]Cloud9Music%%Coba Round 2\n[end record]", order)

        self.assertEqual(serato.send_crate("Coba Round 2", songs, self.data)["added"], 0)   # again: nothing new
        self.assertEqual(len(serato.library_paths((self.main / "database V2").read_bytes())), 2)

        serato.undo(self.data)                                                  # undoes the second send
        serato.undo(self.data)                                                  # and the first
        self.assertEqual((self.main / "database V2").read_bytes(), self.before)
        self.assertFalse((self.main / "Subcrates" / "Cloud9Music%%Coba Round 2.crate").exists())
        self.assertFalse((self.main / "neworder.pref").exists())

    def drive(self, name="Drive"):
        root = self.tmp / name
        root.mkdir(exist_ok=True)
        c = song(root / "c.wav")
        return root / "_Serato_", c, mock.patch.object(serato, "library_for", lambda path: (root / "_Serato_", "c.wav"))

    def later(self, f):
        t = f.stat().st_mtime + 60
        os.utime(f, (t, t))

    def test_new_songs_get_seratos_own_name_for_their_file_type(self):
        for name, kind in (("x.wav", "wave"), ("x.WAV", "wave"), ("x.aif", "aiff"), ("x.aiff", "aiff"),
                           ("x.m4a", "quicktime"), ("x.mp3", "mp3"), ("x.flac", "flac")):
            entry = serato._track(str(song(self.tmp / name)), name, {})
            self.assertIn(serato._rec("ttyp", serato._txt(kind)), entry, name)

    def test_undo_keeps_what_serato_saved_after_the_send(self):
        lib, c, there = self.drive()
        with there:
            serato.send_crate("First", [{"path": str(c)}], self.data)           # creates the drive's library
        db = lib / "database V2"
        db.write_bytes(db.read_bytes() + b"more from Serato")
        self.later(db)
        (lib / "History").mkdir()
        saved = db.read_bytes()
        with self.assertRaisesRegex(serato.SendError, "First” was sent, so Undo left it alone to keep the newer changes"):
            serato.undo(self.data)
        with self.assertRaisesRegex(serato.SendError, "left it alone"):         # nothing before it: it says so again
            serato.undo(self.data)
        self.assertEqual(db.read_bytes(), saved)
        self.assertTrue((lib / "Subcrates" / "Cloud9Music%%First.crate").exists())
        self.assertTrue((lib / "History").exists())

    def test_undo_removes_a_library_it_made_but_not_other_files_in_it(self):
        for extra in (None, "Recording.wav"):
            lib, c, there = self.drive()
            with there:
                serato.send_crate("First", [{"path": str(c)}], self.data)
            if extra:
                (lib / extra).write_bytes(b"the DJ's own")
            serato.undo(self.data)
            self.assertEqual([p.name for p in lib.glob("*")], [extra] if extra else [])
            self.assertEqual(lib.exists(), bool(extra))

    def test_a_send_that_stays_does_not_hold_back_the_one_before_it(self):
        for why, says in (("changed", "newer changes"), ("away", "isn't connected")):
            serato.send_crate("On the Mac", [{"path": str(self.b)}], self.data)
            lib, c, there = self.drive(why)
            with there:
                serato.send_crate("On the drive", [{"path": str(c)}], self.data)
            if why == "changed":
                self.later(lib / "database V2")
            on_drive = (lib / "database V2").read_bytes()
            gone = lambda path, away=why == "away", at=str(lib): away and path.startswith(at)   # noqa: E731
            with mock.patch.object(serato, "_drive_away", gone):
                with self.assertRaisesRegex(serato.SendError, says):
                    serato.undo(self.data)
                self.assertNotEqual((self.main / "database V2").read_bytes(), self.before)
                self.assertEqual(serato.undo(self.data), {"undone": "Cloud9Music › On the Mac"})
            self.assertEqual((self.main / "database V2").read_bytes(), self.before)
            self.assertEqual((lib / "database V2").read_bytes(), on_drive)
            if why == "away":                                                   # connected again: still undone
                self.assertEqual(serato.undo(self.data), {"undone": "Cloud9Music › On the drive"})
                self.assertFalse(lib.exists())

    def test_a_drive_is_away_only_when_its_volume_folder_is_missing(self):
        with mock.patch.object(serato.os.path, "isdir", lambda p: p == "/Volumes/Here"):
            self.assertTrue(serato._drive_away("/Volumes/Gone/Music/a.wav"))
            self.assertFalse(serato._drive_away("/Volumes/Here/Music/a.wav"))
            self.assertFalse(serato._drive_away("/Users/dj/Music/a.wav"))

    def test_refuses_while_serato_is_open(self):
        with mock.patch.object(serato, "running", lambda: True):
            with self.assertRaises(serato.SendError):
                serato.send_crate("x", [{"path": str(self.a)}], self.data)

    def test_names_that_would_break_a_file_name(self):
        self.assertEqual(serato.crate_name("Sets / 50% off: Peak?"), "Cloud9Music%%Sets - 50- off- Peak-")


class SendAnalysis(unittest.TestCase):
    def setUp(self):
        import mutagen
        from mutagen.id3 import GEOB
        import seratotags as st
        self.st = st
        self.tmp = Path(tempfile.mkdtemp())
        self.data = self.tmp / "appdata"
        self.data.mkdir()
        self.f = song(self.tmp / "song.wav")
        with wave.open(str(self.f), "wb") as w:            # 40 s, so cues fit
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(44100)
            w.writeframes(b"\0\0" * 44100 * 40)
        m = mutagen.File(str(self.f))
        m.add_tags()
        yours = st.markers2([{"index": 0, "start": 1.0, "name": "Mine", "rgb": "#ff0000"}], lock=False)
        m.tags.add(GEOB(encoding=0, mime="application/octet-stream", filename="", desc="Serato Markers2", data=yours))
        m.save()
        self.yours = yours
        p = mock.patch.object(serato, "running", lambda: False)
        p.start()
        self.addCleanup(p.stop)

    def frames(self):
        import mutagen
        return {fr.desc: bytes(fr.data) for fr in mutagen.File(str(self.f)).tags.getall("GEOB")}

    def test_grid_and_cues_go_in_yours_stay_and_undo_restores(self):
        r = {"bpm": 120.0, "downbeat": 0.5, "sections": [{"start": 0.5, "end": 40, "bpm": 120.0, "beat": 1}],
             "duration": 40.0, "key": "Am", "cues_edited": True,
             "cues": [{"pad": "A", "start": 0.5, "name": "Start", "rgb": "#28e214"},
                      {"pad": "B", "start": 20.0, "name": "Drop", "rgb": "#e62828"},
                      {"pad": "C", "start": 24.0, "end": 28.0, "name": "Loop", "rgb": "#b432ff"}]}
        rep = serato.send_analysis([{"path": str(self.f), "result": r, "title": "song"}], self.data)
        self.assertEqual((rep["sent"], rep["hot_cues"], rep["kept_yours"]), (1, 2, 1))     # pad A is yours
        fr = self.frames()
        self.assertEqual(struct.unpack(">d", fr["Serato Tempo Map"][24:32])[0], 120.0)
        cues = {(n, d[1]): (struct.unpack(">I", d[2:6])[0], d) for n, d in self.st.read_markers2(fr["Serato Markers2"])
                if n in ("CUE", "LOOP")}
        self.assertEqual(cues[("CUE", 0)][0], 1000)                                      # yours, where it was
        self.assertIn(b"Mine", cues[("CUE", 0)][1])
        self.assertEqual(cues[("CUE", 1)][0], 20000)                                     # the app's drop
        self.assertEqual(cues[("LOOP", 2)][0], 24000)
        self.assertEqual(dict(self.st.read_markers2(fr["Serato Markers2"]))["BPMLOCK"], b"\x01")

        rep2 = serato.send_analysis([{"path": str(self.f), "result": r, "title": "song"}], self.data)
        self.assertEqual(rep2["kept_yours"], 1)          # second send: yours from the first send still stay
        self.assertIn(b"Mine", b"".join(d for n, d in self.st.read_markers2(self.frames()["Serato Markers2"])))

        serato.undo(self.data)
        serato.undo(self.data)
        fr = self.frames()
        self.assertEqual(fr.get("Serato Markers2"), self.yours)                          # back to just yours
        self.assertNotIn("Serato Tempo Map", fr)


if __name__ == "__main__":
    unittest.main()
