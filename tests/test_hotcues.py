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
    def bars(self, cues):
        """{pad: bar}, after checking what holds for every song."""
        out = {c["pad"]: (c["start"] - D0) / BAR for c in cues}
        for b in out.values():
            self.assertAlmostEqual(b, round(b), places=2)                               # on a bar line
        spots = sorted(out.values())
        for a, b in zip(spots, spots[1:]):
            self.assertGreaterEqual(b - a, hotcues.MIN_GAP_BARS - 0.01)
        self.assertFalse({"G", "H"} & set(out))                                         # yours
        self.assertEqual([c["color"] for c in cues], [hotcues.PAD_COLOR[c["pad"]] for c in cues])
        return {pad: round(b) for pad, b in out.items()}

    def test_every_pad_has_its_own_job(self):
        cues = hotcues.auto(track([(0, "Intro"), (32, "Chorus"), (64, "Down"), (80, "Chorus"), (144, "Outro")]))
        self.assertEqual(self.bars(cues), {"A": 0, "B": 16, "C": 32, "D": 64, "E": 80, "F": 144})
        self.assertEqual([c["name"] for c in cues], ["Start", "Mix in", "Drop", "Break", "Drop 2", "Mix out"])

    def test_a_missing_moment_leaves_its_pad_empty(self):
        one_drop = [(0, "Intro"), (32, "Chorus"), (64, "Outro")]
        self.assertEqual(self.bars(hotcues.auto(track(one_drop, bars=80))), {"A": 0, "B": 16, "C": 32, "F": 64})
        # the last chorus ends in the breakdown: mixing out waits for the outro
        self.assertEqual(self.bars(hotcues.auto(track([(0, "Intro"), (16, "Chorus"), (48, "Down"), (64, "Outro")], bars=80))),
                         {"A": 0, "B": 8, "C": 16, "D": 48, "F": 64})
        self.assertEqual(self.bars(hotcues.auto(track([(0, "Intro"), (8, "Chorus")]))), {"A": 0, "C": 8})

    def test_no_drop_gets_the_first_bars(self):
        cues = hotcues.auto(track())
        self.assertEqual(self.bars(cues), {"A": 0, "B": 8, "C": 16, "D": 24})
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

    def test_automatic_cues_saved_before_the_fixed_pads_are_left_out(self):
        old = lambda pad, bar, name, color: {"pad": pad, "start": round(at(bar), 3), "name": name, "color": color}  # noqa: E731
        saved = [old("A", 0, "Start", 22), old("B", 8, "-24", 1), old("C", 24, "-8", 9), old("D", 33, "Drop", 42),
                 old("E", 64, "Break", 56), old("F", 144, "Outro", 36)]                 # the drop was moved by a bar
        self.assertEqual(gridjobs.cues_of(dict(self.r, cues_edited=True, cues=saved), False), [saved[3]])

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
