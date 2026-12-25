"""Automatic hot cues land on the bar lines where DJs cue, and hand edits are checked before they're saved.

Run: .venv/bin/python -m unittest tests.test_hotcues
"""
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import gridjobs  # noqa: E402
import hotcues  # noqa: E402

BPM, D0 = 128.0, 0.5
BAR = 4 * 60 / BPM


def at(bar):
    return D0 + bar * BAR


def track(phrases=(), vocals=(), bars=160):
    return {"bpm": BPM, "downbeat": D0, "duration": at(bars), "sections": [{"bpm": BPM}],
            "phrases": [{"start": at(b), "kind": k} for b, k in phrases],
            "vocals": [{"start": at(b)} for b in vocals]}


class Auto(unittest.TestCase):
    def check_layout(self, cues):
        bars = [(c["start"] - D0) / BAR for c in cues]
        self.assertLessEqual(len(cues), hotcues.MAX_AUTO)
        self.assertEqual([c["pad"] for c in cues], list(hotcues.PADS[:len(cues)]))     # A, B, C… in track order
        self.assertEqual(bars, sorted(bars))
        for b in bars:
            self.assertAlmostEqual(b, round(b), places=2)                               # on a bar line
        for a, b in zip(bars, bars[1:]):
            self.assertGreaterEqual(b - a, hotcues.MIN_GAP_BARS - 0.01)
        return [round(b) for b in bars]

    def test_club_track_counts_into_the_drop(self):
        cues = hotcues.auto(track([(0, "Intro"), (32, "Chorus"), (64, "Down"), (80, "Chorus"), (144, "Outro")],
                                  vocals=[16]))
        bars = self.check_layout(cues)
        names = {c["name"]: round((c["start"] - D0) / BAR) for c in cues}
        self.assertEqual(cues[0]["name"], "Start")
        self.assertEqual(bars[0], 0)
        self.assertEqual(names["Drop"], 32)
        self.assertEqual(names["-8"], 24)
        self.assertEqual(names["-16"], 16)

    def test_no_phrases_gets_an_8_bar_ladder(self):
        cues = hotcues.auto(track())
        self.assertEqual(self.check_layout(cues), [0, 8, 16, 24, 32])
        self.assertEqual(cues[1]["name"], "Bar 9")

    def test_too_short_or_no_grid_gets_none(self):
        self.assertEqual(hotcues.auto(track(bars=6)), [])
        self.assertEqual(hotcues.auto({"duration": 300}), [])


class Clean(unittest.TestCase):
    def test_tidies_and_clamps(self):
        out = hotcues.clean([{"pad": "b", "start": 10, "name": "x" * 40, "color": 999},
                             {"pad": "A", "start": 1, "end": 500}], duration=300)
        self.assertEqual([c["pad"] for c in out], ["A", "B"])
        self.assertEqual(out[0]["end"], 300)                  # a loop dragged past the end stops at the end
        self.assertEqual(out[1]["color"], 22)                 # unknown colour falls back to green
        self.assertEqual(len(out[1]["name"]), 24)

    def test_refuses_bad_cues(self):
        for cues in ([{"pad": "A", "start": 1}, {"pad": "A", "start": 2}],    # two on one pad
                     [{"pad": "Z", "start": 1}],
                     [{"pad": "A", "start": 400}],                         # past the end
                     [{"pad": "A", "start": 10, "end": 10}]):              # loop with no length
            with self.assertRaises(ValueError):
                hotcues.clean(cues, duration=300)


class LoopSize(unittest.TestCase):
    def test_rekordbox_codes(self):
        beat = 60 / BPM
        self.assertEqual(hotcues.beat_loop_size(0, 8 * beat, BPM), (8 << 16) | 1)
        self.assertEqual(hotcues.beat_loop_size(0, beat / 4, BPM), (1 << 16) | 4)
        self.assertEqual(hotcues.beat_loop_size(0, 2.75 * beat, BPM), (11 << 16) | 4)
        self.assertEqual(hotcues.beat_loop_size(0, beat / 3, BPM), 0)      # not a 32nd-beat length: free loop
        self.assertEqual(hotcues.beat_loop_size(0, 1, None), 0)


class HotCuesOff(unittest.TestCase):
    """With "Hot cues" unticked, nothing shows, sends or exports automatic cues; your own still go."""
    def setUp(self):
        self.r = track([(0, "Intro"), (32, "Chorus"), (64, "Down"), (80, "Chorus"), (144, "Outro")])
        self.r["sections"] = [{"start": D0, "end": at(160), "bpm": BPM, "beat": 1}]
        for p, end in zip(self.r["phrases"], (32, 64, 80, 144, 160)):
            p["end"] = at(end)
        self.auto = hotcues.auto(self.r)
        self.assertGreater(len(self.auto), 3)

    def test_untouched_track_has_none(self):
        self.assertEqual(gridjobs.cues_of(self.r, False), [])
        self.assertEqual(gridjobs.cues_of(self.r, True), self.auto)

    def test_automatic_cues_saved_with_an_edit_are_left_out(self):
        saved = [dict(c) for c in self.auto]
        saved[1]["name"] = "Mine"                                   # one renamed, one made a loop, one moved
        saved[2]["end"] = saved[2]["start"] + 2
        saved[3]["start"] += 4 * BAR
        r = dict(self.r, cues_edited=True, cues=saved)
        self.assertEqual(gridjobs.cues_of(r, False), saved[1:4])
        self.assertEqual(gridjobs.cues_of(r, True), saved)

    def test_list_and_xml_follow_the_box(self):
        item = {"i": 0, "path": "/x/a.mp3", "title": "a", "status": "done", "result": self.r, "hot_cues": False}
        self.assertEqual(gridjobs.Batches._item_view(item)["cues"], [])
        mine = [{"pad": "C", "start": 40.0, "name": "Mine", "color": 42, "rgb": "#e62828"}]
        with tempfile.TemporaryDirectory() as d:
            xml = lambda it: Path(gridjobs.export_grids("b", [it], Path(d), hot_cues=False)["xml"]).read_text()  # noqa: E731
            self.assertNotRegex(xml(item), r'Num="[0-7]"')
            out = xml(dict(item, result=dict(self.r, cues_edited=True, cues=mine)))
            self.assertEqual(re.findall(r'Name="(\w+)"[^>]*Num="([0-7])"', out), [("Mine", "2")])


if __name__ == "__main__":
    unittest.main()
