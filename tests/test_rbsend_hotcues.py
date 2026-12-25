"""Sending hot cues into rekordbox's library never harms your own cues.

Runs on a COPY of a rekordbox library, never the live one:
    C9_RB_TEST_DB=/path/to/copy/of/master.db  C9_RB_TEST_SHARE=/path/to/rekordbox/share \\
    .venv/bin/python -m unittest tests.test_rbsend_hotcues
Without those two set (or if they don't exist) the test is skipped.

Checks, on one track that already has a hot cue of yours:
1. the first send adds the app's cues (a point and loops of uneven length) and leaves every cue of yours as it was;
   an app cue on a pad you use, or within a bar of one of your cues, is left out;
2. a cue of the app's that you changed in rekordbox survives the next send; the others are replaced, not doubled;
3. Undo puts the library back as it was before the last send.
"""
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

DB = os.environ.get("C9_RB_TEST_DB", "")
SHARE = os.environ.get("C9_RB_TEST_SHARE", "")


def _connect(path):
    from sqlcipher3 import dbapi2 as sq
    import pyrekordbox.masterdb.database as rbdb
    con = sq.connect(path)
    con.execute(f"PRAGMA key='{rbdb.deobfuscate(rbdb.BLOB)}'")
    return con


def _cues(db_path, cid):
    con = _connect(db_path)
    try:
        return con.execute("SELECT UUID, Kind, InMsec, OutMsec, BeatLoopSize, ColorTableIndex, Comment FROM djmdCue "
                           "WHERE ContentID=? AND rb_local_deleted=0 ORDER BY Kind, InMsec", (cid,)).fetchall()
    finally:
        con.close()


@unittest.skipUnless(DB and SHARE and os.path.isfile(DB) and os.path.isdir(SHARE),
                     "set C9_RB_TEST_DB (a copy of master.db) and C9_RB_TEST_SHARE")
class SendHotCues(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.db = str(self.dir / "master.db")
        shutil.copy2(DB, self.db)
        (self.dir / "data").mkdir()
        con = _connect(self.db)
        try:   # a track with exactly one hot cue of yours (pad A) and its analysis files on hand
            rows = con.execute("""SELECT c.ID, c.FolderPath, c.AnalysisDataPath, c.BPM, c.Length FROM djmdContent c
                WHERE c.rb_local_deleted=0 AND c.AnalysisDataPath IS NOT NULL AND c.ID IN
                (SELECT ContentID FROM djmdCue WHERE rb_local_deleted=0 AND Kind>0 GROUP BY ContentID
                 HAVING count(*)=1 AND max(Kind)=1)""").fetchall()
            copied = set(con.execute("""SELECT Title, ArtistID FROM djmdContent WHERE rb_local_deleted=0
                                        GROUP BY Title, ArtistID HAVING count(*) > 1""").fetchall())
            rows = [r for r in rows if (con.execute("SELECT Title, ArtistID FROM djmdContent WHERE ID=?", (r[0],)).fetchone()
                                        not in copied)]               # no copies of it: the counts stay exact
        finally:
            con.close()
        pick = next((r for r in rows if r[3] and r[4] and os.path.isfile(SHARE + r[2])
                     and os.path.isfile(SHARE + r[2][:-3] + "EXT")), None)
        if pick is None:
            self.skipTest("no track with one hot cue and its analysis files in this library")
        self.cid, self.path, anlz, bpm100, length = pick
        for ext in ("DAT", "EXT"):
            dst = self.dir / "share" / (anlz[:-3] + ext).lstrip("/")
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(SHARE + anlz[:-3] + ext, dst)
        self.bpm = bpm100 / 100
        self.yours = _cues(self.db, self.cid)
        self.your_ms = self.yours[0][2]

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _send(self, cues, hot_cues=True, edited=True):
        import rbsend
        beat = 60 / self.bpm
        r = {"bpm": self.bpm, "sections": [{"start": 0.0, "end": 9e9, "bpm": self.bpm, "beat": 1}], "downbeat": 0.0,
             "duration": 0.0, "rb_shift": 0.0, "cues_edited": edited, "cues": cues}
        r["duration"] = max(c.get("end", c["start"]) for c in cues) + 32 * beat
        return rbsend.send([{"path": self.path, "rb_id": self.cid, "result": r, "title": "test"}], self.db,
                           self.dir / "data", "test", hot_cues=hot_cues, _allow_running=True)

    def test_send_keeps_yours_replaces_ours_and_undoes(self):
        import rbsend
        beat, y = 60 / self.bpm, self.your_ms / 1000
        far = y + 64 * beat                                   # well away from your cue
        cues = [{"pad": "A", "start": far, "name": "on your pad", "color": 22},             # your pad: left out
                {"pad": "B", "start": y + 0.2 * beat, "name": "near yours", "color": 9},    # within a bar: left out
                {"pad": "C", "start": far + 8 * beat, "name": "Point", "color": 42},
                {"pad": "D", "start": far + 16 * beat, "end": far + 19 * beat, "name": "Loop 3", "color": 56},
                {"pad": "E", "start": far + 24 * beat, "end": far + 26.75 * beat, "name": "Loop 2.75", "color": 36}]
        rep = self._send(cues)
        self.assertEqual((rep["sent"], rep["hot_cues"], rep["kept_yours"]), (1, 3, 2))
        after1 = _cues(self.db, self.cid)
        self.assertIn(self.yours[0], after1)                  # yours, exactly as it was
        by_name = {row[6]: row for row in after1}
        self.assertEqual(by_name["Loop 3"][4], (3 << 16) | 1)
        self.assertEqual(by_name["Loop 2.75"][4], (11 << 16) | 4)
        self.assertEqual(by_name["Point"][3], -1)

        # you rename one of the app's cues in rekordbox
        con = _connect(self.db)
        con.execute("UPDATE djmdCue SET Comment='mine now' WHERE UUID=?", (by_name["Point"][0],))
        con.commit()
        con.close()
        before2 = _cues(self.db, self.cid)

        self._send(cues)
        after2 = _cues(self.db, self.cid)
        names = [row[6] for row in after2]
        self.assertIn(self.yours[0], after2)
        self.assertIn("mine now", names)                      # your change survived
        self.assertEqual(names.count("Loop 3"), 1)            # replaced, not doubled
        self.assertEqual(names.count("Loop 2.75"), 1)
        self.assertNotIn("Point", names)                      # its pad is taken by your renamed cue now

        rbsend.undo(self.dir / "data", _allow_running=True)
        self.assertEqual(_cues(self.db, self.cid), before2)

    def test_cues_you_edited_go_even_with_hot_cues_off(self):
        beat, y = 60 / self.bpm, self.your_ms / 1000
        cues = [{"pad": "C", "start": y + 64 * beat, "name": "Mine", "color": 42}]
        self.assertEqual(self._send(cues, hot_cues=False, edited=False)["hot_cues"], 0)   # automatic ones: off
        rep = self._send(cues, hot_cues=False, edited=True)                                # placed by hand: sent
        self.assertEqual(rep["hot_cues"], 1)
        self.assertIn("Mine", [row[6] for row in _cues(self.db, self.cid)])

    def test_copies_of_the_same_song_get_the_cues_too(self):
        con = _connect(self.db)
        cols = [r[1] for r in con.execute("PRAGMA table_info(djmdContent)")]
        row = dict(zip(cols, con.execute("SELECT * FROM djmdContent WHERE ID=?", (self.cid,)).fetchone()))
        def add(new_id, **kw):
            r = row | {"ID": new_id, "UUID": f"c9-test-{new_id}", "FolderPath": "/nowhere/copy.mp3"} | kw
            con.execute(f"INSERT INTO djmdContent ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", [r[c] for c in cols])
        add("990000001")                                              # the same song, another entry
        add("990000002", Length=(row["Length"] or 0) + 40)            # same title, a different song
        con.commit()
        con.close()
        beat, y = 60 / self.bpm, self.your_ms / 1000
        rep = self._send([{"pad": "C", "start": y + 64 * beat, "name": "Copied", "color": 42}])
        self.assertEqual(rep["copies"], 1)
        self.assertIn("Copied", [r[6] for r in _cues(self.db, "990000001")])
        self.assertEqual(_cues(self.db, "990000002"), [])
        self._send([{"pad": "C", "start": y + 64 * beat, "name": "Copied", "color": 42}])          # sent again:
        self.assertEqual([r[6] for r in _cues(self.db, "990000001")].count("Copied"), 1)     # replaced, not doubled

    def test_a_copy_that_starts_later_gets_its_cues_later(self):
        import subprocess
        import beatgrid
        def make(name, *source):
            out = str(self.dir / name)
            subprocess.run([str(Path(sys.executable).parent / "ffmpeg"), "-v", "error", "-y", *source, "-map", "0:a:0",
                            "-t", "120", "-b:a", "192k", out], check=True)
            return out
        later = make("later.mp3", "-i", self.path, "-af", "adelay=46:all=1")
        early = make("early.mp3", "-ss", "0.5", "-i", self.path)
        other = make("other.mp3", "-f", "lavfi", "-i", "anoisesrc=seed=3:duration=120")
        con = _connect(self.db)
        cols = [r[1] for r in con.execute("PRAGMA table_info(djmdContent)")]
        row = dict(zip(cols, con.execute("SELECT * FROM djmdContent WHERE ID=?", (self.cid,)).fetchone()))
        for i, f in (("990000001", later), ("990000002", early), ("990000003", other)):
            r = row | {"ID": i, "UUID": f"c9-test-{i}", "FolderPath": f, "FileSize": 1}
            con.execute(f"INSERT INTO djmdContent ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", [r[c] for c in cols])
        con.commit()
        con.close()
        self._send([{"pad": "C", "start": 0.1, "name": "First", "color": 42},
                    {"pad": "D", "start": self.your_ms / 1000 + 64 * 60 / self.bpm, "name": "Copied", "color": 42}])
        t = self.your_ms / 1000 + 64 * 60 / self.bpm
        def at(cid):
            return {r[6]: r[2] / 1000 for r in _cues(self.db, cid)}
        self.assertAlmostEqual(at("990000001")["Copied"], t + 0.046 + beatgrid.mp3_trim(later), delta=0.003)
        self.assertAlmostEqual(at("990000002")["Copied"], t - 0.5 + beatgrid.mp3_trim(early), delta=0.03)
        self.assertNotIn("First", at("990000002"))                    # before that copy starts
        self.assertEqual(at("990000003"), {})                         # another recording with the same name

    def _entry(self):
        con = _connect(self.db)
        try:
            return con.execute("""SELECT c.Title, a.Name, c.Length, c.FileSize, c.BPM FROM djmdContent c LEFT JOIN
                djmdArtist a ON a.ID=c.ArtistID WHERE c.ID=?""", (self.cid,)).fetchone()
        finally:
            con.close()

    def _send_from_elsewhere(self, **kw):
        """Send the song as analyzed in a folder that no longer holds it (kw: what differs)."""
        import rbsend
        title, artist, length, size, _ = self._entry()
        r = {"bpm": 99.0, "sections": [{"start": 0.0, "end": 9e9, "bpm": 99.0, "beat": 1}], "downbeat": 0.0,
             "duration": float(length), "rb_shift": 0.0, "cues": []}
        it = {"path": "/nowhere/else.mp3", "title": title, "artist": artist, "size": size, "result": r} | kw
        return rbsend.send([it], self.db, self.dir / "data", "test", _allow_running=True)

    def test_a_song_from_another_folder_is_found_by_title_artist_and_length(self):
        import rbsend
        before = self._entry()[4]
        self.assertEqual(self._send_from_elsewhere()["sent"], 1)
        self.assertEqual(self._entry()[4], 9900)
        rbsend.undo(self.dir / "data", _allow_running=True)
        self.assertEqual(self._entry()[4], before)

    def test_same_title_but_another_file_changes_nothing(self):
        files = {f: f.read_bytes() for f in (self.dir / "share").rglob("*") if f.is_file()}
        before = self._entry()
        rep = self._send_from_elsewhere(size=12345)
        self.assertEqual((rep["sent"], len(rep["skipped"])), (0, 1))
        self.assertEqual(self._entry(), before)
        self.assertEqual({f: f.read_bytes() for f in files}, files)

    def test_an_exact_entry_wins_over_a_song_found_by_title(self):
        import rbsend
        title, artist, length, size, _ = self._entry()
        def item(bpm, **kw):
            r = {"bpm": bpm, "sections": [{"start": 0.0, "end": 9e9, "bpm": bpm, "beat": 1}], "downbeat": 0.0,
                 "duration": float(length), "rb_shift": 0.0, "cues": []}
            return {"title": title, "artist": artist, "size": size, "result": r} | kw
        rep = rbsend.send([item(99.0, path="/nowhere/else.mp3"), item(101.0, path=self.path)], self.db,
                          self.dir / "data", "test", _allow_running=True)
        self.assertEqual((rep["sent"], len(rep["skipped"])), (1, 1))
        self.assertEqual(self._entry()[4], 10100)


if __name__ == "__main__":
    unittest.main()
