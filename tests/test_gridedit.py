"""Correcting a grid by hand: a small nudge moves the phrases with it, a bigger change works them out again; and
Snap to kick.

Run: .venv/bin/python -m unittest tests.test_gridedit
"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import beatgrid  # noqa: E402
import gridjobs  # noqa: E402
import waveform  # noqa: E402

GRID = {"start": 0.2, "end": 200.0, "bpm": 120.0, "beat": 1}


class GridEdits(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="c9-grid-")
        self.addCleanup(tmp.cleanup)
        song = Path(tmp.name) / "a.wav"
        song.write_bytes(b"x")
        self.b = gridjobs.Batches(gridjobs.GridStore(Path(tmp.name) / "grids.db"), workers=1)
        self.addCleanup(self.b.edits.shutdown)
        self.addCleanup(self.b.pool.shutdown)
        result = {"sections": [dict(GRID)], "bpm": 120.0, "duration": 200.0, "has_vocals": True, "vocal_share": 0.5,
                  "phrases": [{"start": 0.2, "end": 16.2, "kind": "Intro", "bars": 8, "beat": 1},
                              {"start": 16.2, "end": 200.0, "kind": "Up", "bars": 92, "beat": 33}],
                  "vocals": [{"start": 16.2, "end": 32.2, "bars": 8}]}
        self.it = {"i": 0, "path": str(song), "status": "done", "result": result}
        self.b.batches["b"] = {"id": "b", "status": "done", "items": [self.it], "options": {}}
        self.jobs = mock.patch.object(self.b.edits, "submit").start()
        self.addCleanup(mock.patch.stopall)

    def edit(self, **grid):
        now = self.it["result"]["sections"][0]
        self.b.edit_grid("b", 0, {k: now[k] for k in ("start", "bpm", "beat")} | grid)
        return self.it["result"]

    def test_a_small_nudge_moves_phrases_and_vocals_without_redoing_them(self):
        r = self.edit(start=0.21)
        self.assertFalse(self.jobs.called)
        self.assertFalse(self.it.get("restructuring"))
        self.assertEqual([(p["start"], p["beat"]) for p in r["phrases"]], [(0.21, 1), (16.21, 33)])
        self.assertEqual((r["vocals"][0]["start"], r["vocals"][0]["end"]), (16.21, 32.21))

    def test_only_tracks_that_changed_are_sent_again(self):
        view = lambda since: self.b.view("b", since=since)      # noqa: E731
        self.b.batches["b"] |= {k: None for k in ("name", "source", "created", "finished", "tags", "export")}
        items = self.b.batches["b"]["items"]
        items += [{"i": 1, "title": "Two", "status": "queued"}, {"i": 2, "title": "Three", "status": "queued"}]
        first = view(0)
        self.assertEqual([t["i"] for t in first["items"]], [0, 1, 2])
        self.assertEqual(view(first["rev"])["items"], [])
        items[1]["status"] = "analyzing"
        second = view(first["rev"])
        self.assertEqual([(t["i"], t["status"]) for t in second["items"]], [(1, "analyzing")])
        self.edit(start=0.21)                                   # an edit counts as a change
        self.assertEqual([t["i"] for t in view(second["rev"])["items"]], [0])
        self.assertEqual([t["i"] for t in view(first["rev"])["items"]], [0, 1])     # a page that missed one gets both
        self.assertEqual(len(view(0)["items"]), 3)

    def test_nudges_that_add_up_are_worked_out_again(self):
        for start in (0.21, 0.22, 0.23):
            self.edit(start=start)
        self.assertFalse(self.jobs.called)
        self.edit(start=0.24)
        self.assertEqual(self.jobs.call_count, 1)

    def test_a_bigger_change_is_worked_out_again(self):
        for change in ({"start": 0.45}, {"bpm": 121.0}, {"beat": 2}):
            self.jobs.reset_mock()
            self.b.edit_grid("b", 0, None)
            self.edit(**change)
            self.assertEqual(self.jobs.call_count, 1, change)

    def test_a_nudge_while_phrases_are_being_redone_still_gets_them(self):
        self.edit(beat=2)
        self.edit(start=0.21)
        self.assertEqual(self.jobs.call_count, 2)

    def test_a_nudge_past_the_start_of_the_song_keeps_bar_1(self):
        self.it["result"]["sections"][0]["start"] = 0.005
        r = self.edit(start=-0.005)
        self.assertFalse(self.jobs.called)
        self.assertEqual((r["sections"][0]["start"], r["sections"][0]["beat"]), (0.495, 2))
        self.assertEqual(r["phrases"][1]["start"], 16.19)

    def test_phrases_placed_by_hand_stay_where_they_are(self):
        self.b.edit_phrases("b", 0, [{"start": 0.2, "kind": "Intro"}, {"start": 24.2, "kind": "Up"}])
        r = self.edit(start=0.21)
        self.assertFalse(self.jobs.called)
        self.assertEqual([p["start"] for p in r["phrases"]], [0.2, 24.2])
        self.assertEqual(r["vocals"][0]["start"], 16.21)


class SnapToKick(unittest.TestCase):
    def test_finds_the_kick_near_the_playhead(self):
        audio = np.random.default_rng(1).normal(0, 0.001, 30 * 44100).astype(np.float32)
        n = np.arange(2000)
        for k in range(58):                                     # a kick every half second from 0.25 s
            at = int((0.25 + k * 0.5) * 44100)
            audio[at:at + 2000] += (np.exp(-n / 60) * np.sin(n * 0.6) + 0.6 * np.exp(-n / 900) * np.sin(n * 0.009))
        click = np.clip(beatgrid._click_rise(audio) * 4, 0, 255).astype(np.uint8)
        for off in (-0.05, 0.0, 0.04):
            self.assertAlmostEqual(waveform.snap_in(click, 10.25 + off, 120.0), 10.25, delta=0.003)

    def test_says_nothing_when_there_is_no_clear_kick(self):
        self.assertIsNone(waveform.snap_in(np.zeros(200000, np.uint8), 10.0, 120.0))
        noise = np.random.default_rng(2).integers(0, 60, 200000).astype(np.uint8)
        self.assertIsNone(waveform.snap_in(noise, 10.0, 120.0))


if __name__ == "__main__":
    unittest.main()
