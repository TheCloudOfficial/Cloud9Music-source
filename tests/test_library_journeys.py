"""Journeys through Send to Serato, Analyze & Prep and the Sync tab's engine on the same songs, each with its Undo.

Run: .venv/bin/python -m unittest tests.test_library_journeys
"""
import io
import struct
import sys
import unittest
from itertools import permutations
from pathlib import Path
from unittest import mock

import mutagen

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import serato  # noqa: E402
import seratotags  # noqa: E402
from libsync.engine import Engine  # noqa: E402
from libsync.safety import SyncError  # noqa: E402
from libsync.tags import cue_entries, decode_markers, encode_markers, read_tags, write_tags  # noqa: E402
from tests.libsync_helpers import SyncCase  # noqa: E402

FLIP = ("FLIP", b"\x00\x01\x00My flip\x00\x01\x00\x00\x00\x00")
COLOUR = ("COLOR", b"\x00\x12\x34\x56")
PREP_BPM, LIBRARY_BPM = 120, 128
REKORDBOX_GRID = [(0.25 + n * 60 / LIBRARY_BPM, n % 4 + 1, float(LIBRARY_BPM)) for n in range(16)]
STEPS = ("send", "prep", "sync")


class Journey(SyncCase):
    def setUp(self):
        super().setUp()
        self.data = self.tmp / "appdata"
        self.data.mkdir()
        for name, value in (("LIBRARY4", self.root), ("running", lambda: False), ("running_dj_apps", lambda: [])):
            self.patch(f"serato.{name}", value)
        self.patch("sys.stderr", io.StringIO())
        write_tags(self.songs[0], {"Serato Markers2": encode_markers([COLOUR, FLIP])})
        self.add_cue(start=700, label="From rekordbox")
        self.add_grid("1", REKORDBOX_GRID)
        self.engine = Engine(self.data / "sync", "1.2.3", process_check=lambda: None)
        self.ids = {}
        self.start = self.state_now()

    def send(self):
        serato.send_crate("Friday", [{"path": str(s), "title": s.stem, "bpm": LIBRARY_BPM} for s in self.songs[:2]],
                          self.data)
        self.ids["send"] = next(e["id"] for e in self.engine.history() if e["source"] == "Friday")

    def prep(self):
        result = {"bpm": float(PREP_BPM), "downbeat": 0.0, "key": "Am", "duration": 1.0, "cues_edited": True,
                  "sections": [{"start": 0.0, "end": 1.0, "bpm": float(PREP_BPM), "beat": 1}],
                  "cues": [{"pad": "B", "start": 3.5, "name": "From the app", "rgb": "#28e214"}]}
        report = serato.send_analysis([{"path": str(self.songs[0]), "result": result}], self.data)
        self.assertEqual((report["sent"], report["skipped"]), (1, []))

    def sync(self):
        report = self.engine.preview(self.settings, None)
        self.engine.apply(report["id"], tags=True)
        self.ids["sync"] = report["id"]

    def undo(self, step):
        if step == "prep":
            serato.undo(self.data)
        else:
            self.engine.restore(self.ids[step])

    def state_now(self):
        def text(song):
            tags = mutagen.File(song).tags
            return {key: tags[key].text for key in ("TBPM", "TKEY", "TCON") if tags is not None and key in tags}
        return self.root.read_bytes(), [(read_tags(song), text(song)) for song in self.songs]

    def bpm(self, song):
        found = self.serato("select bpm from asset where file_name=?", song.name)
        return found[0][0] if found else None

    def cue_names(self):
        return sorted(data[12:].split(b"\0")[0].decode() for _, data in cue_entries(read_tags(self.songs[0])))

    def grid(self):
        first, bpm = struct.unpack_from(">ff", read_tags(self.songs[0])["Serato BeatGrid"], 6)
        return round(first, 2), bpm

    def fresh(self):
        self.tearDown()
        self.doCleanups()
        self.setUp()

    @staticmethod
    def cues_after(done):
        cues = []
        for step in done:
            if step == "sync":
                cues = ["From rekordbox"]
            elif step == "prep":
                cues.append("From the app")
        return sorted(cues)

    def check(self, done):
        tags = read_tags(self.songs[0])
        self.assertIn(FLIP, decode_markers(tags["Serato Markers2"]))
        if "prep" in done:
            self.assertEqual(self.grid()[1], PREP_BPM)
            self.assertIn(("BPMLOCK", b"\1"), decode_markers(tags["Serato Markers2"]))
            self.assertEqual(struct.unpack_from(">d", tags["Serato Tempo Map"], 24)[0], PREP_BPM)
        elif "sync" in done:
            self.assertEqual(self.grid(), (0.25, LIBRARY_BPM))
        self.assertEqual(self.cue_names(), self.cues_after(done))
        library = [step for step in done if step != "prep"]
        if library:
            analyzed_first = done[0] == "prep"
            self.assertEqual(self.bpm(self.songs[0]), PREP_BPM if analyzed_first else LIBRARY_BPM)
            self.assertEqual(self.bpm(self.songs[1]), LIBRARY_BPM)
            self.assertNotIn((None,), self.serato("select bpm from asset"))

    def test_every_order_undone_newest_first_gives_each_state_back(self):
        for order in permutations(STEPS):
            with self.subTest(order=" > ".join(order)):
                self.fresh()
                states = []
                for number, step in enumerate(order, 1):
                    states.append(self.state_now())
                    getattr(self, step)()
                    self.check(order[:number])
                for step in reversed(order):
                    if step == "sync":
                        self.engine.restore(self.ids["sync"])
                    else:
                        serato.undo(self.data)
                    self.assertEqual(self.state_now(), states.pop(), step)

    def test_every_order_undone_oldest_first_loses_nothing_and_ends_at_the_start(self):
        for order in permutations(STEPS):
            with self.subTest(order=" > ".join(order)):
                self.fresh()
                for step in order:
                    getattr(self, step)()
                waiting, refused = list(order), []
                for _ in range(6):
                    for step in list(waiting):
                        if step == "prep" and "send" in waiting and order.index("send") > order.index("prep"):
                            continue                         # this button undoes the newer send first
                        before = self.state_now()
                        try:
                            self.undo(step)
                        except (serato.SendError, SyncError):
                            refused.append(step)
                            self.assertEqual(self.state_now(), before, f"{step} was refused but changed something")
                        else:
                            waiting.remove(step)
                            self.assertEqual(self.cue_names(), self.cues_after(waiting))
                self.assertEqual(waiting, [])
                self.assertTrue(refused)
                self.assertEqual(self.state_now(), self.start)

    def test_undoing_the_analysis_keeps_the_cues_a_later_sync_wrote(self):
        self.prep()
        self.sync()
        synced = self.state_now()
        with self.assertRaisesRegex(serato.SendError, "changed after the send.*: one.wav.*Sync tab"):
            serato.undo(self.data)
        self.assertEqual(self.state_now(), synced)
        self.undo("sync")
        serato.undo(self.data)
        self.assertEqual(self.state_now(), self.start)

    def test_a_flip_made_after_the_analysis_survives_its_undo(self):
        self.prep()
        mine = ("FLIP", b"\x00\x01\x01Late flip\x00\x01\x00\x00\x00\x00")
        entries = decode_markers(read_tags(self.songs[0])["Serato Markers2"])
        seratotags.write(str(self.songs[0]), {"Serato Markers2": encode_markers([*entries, mine])})
        with self.assertRaisesRegex(serato.SendError, "changed after the send"):
            serato.undo(self.data)
        self.assertIn(mine, decode_markers(read_tags(self.songs[0])["Serato Markers2"]))

    def test_ten_small_sends_never_cost_a_big_sync_its_undo(self):
        self.sync()
        with mock.patch.object(serato, "_stamp", side_effect=(f"{n:02d}" for n in range(12))):
            for number in range(11):
                serato.send_crate(f"Set {number}", [{"path": str(self.songs[1])}], self.data)
        self.assertIn(self.ids["sync"], [entry["id"] for entry in self.engine.history(limit=None)])
        self.engine.restore(self.ids["sync"], keep_changes=True)
        self.assertEqual(self.state_now()[1], self.start[1])


if __name__ == "__main__":
    unittest.main()
