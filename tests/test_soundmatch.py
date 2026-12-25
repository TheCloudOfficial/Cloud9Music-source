"""Sound match (soundmatch.py) and Cloud Catch's "In this set's sound", on made-up audio.
Run: .venv/bin/python -m unittest tests.test_soundmatch
"""
import sys
import tempfile
import threading
import unittest
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from flask import Flask  # noqa: E402

import setid  # noqa: E402
import soundmatch as sm  # noqa: E402

FFMPEG = str(ROOT / ".venv" / "bin" / "ffmpeg")
SR = sm.SR
FOUR, OFF = [0, 1, 2, 3], [0.5, 1.5, 2.5, 3.5]


def track(bpm, kicks, hats, bass_hz, seconds=24, seed=1):
    rng = np.random.default_rng(seed)
    y = np.zeros(int(seconds * SR))
    beat = 60 / bpm
    t = np.arange(int(0.15 * SR)) / SR
    kick = np.sin(2 * np.pi * 55 * t) * np.exp(-t * 25)
    for bar in np.arange(0, seconds, 4 * beat):
        for positions, hit in ((kicks, kick), (hats, 0.3 * rng.standard_normal(len(t)) * np.exp(-t * 60))):
            for pos in positions:
                i = int((bar + pos * beat) * SR)
                y[i:i + len(hit)] += hit[:max(0, len(y) - i)]
    return y + 0.15 * np.sin(2 * np.pi * bass_hz * np.arange(len(y)) / SR)


def pad(seconds=24):
    time = np.arange(int(seconds * SR)) / SR
    return 0.1 * sum(np.sin(2 * np.pi * f * time) for f in (220, 277.2, 329.6, 440)) * (1 + 0.5 * np.sin(2 * np.pi * 0.1 * time))


def save(path, y):
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, SR, 0, "NONE", ""))
        w.writeframes((np.clip(y / max(1, np.abs(y).max()), -1, 1) * 32767).astype(np.int16).tobytes())
    return str(path)


class Engine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        cls.files = {"house_a": save(d / "house_a.wav", track(124, FOUR, OFF, 55)),
                     "house_b": save(d / "house_b.wav", track(125, FOUR, OFF, 62)),
                     "breakbeat": save(d / "breakbeat.wav", track(172, [0, 2.5], [1, 3, 3.5], 45)),
                     "ambient": save(d / "ambient.wav", pad()),
                     "quiet": save(d / "quiet.wav", 0.25 * track(124, FOUR, OFF, 55))}
        cls.f = {k: sm.analyze_track(p, FFMPEG) for k, p in cls.files.items()}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_tempo(self):
        for name, bpm in (("house_a", 124), ("house_b", 125), ("breakbeat", 172)):
            self.assertAlmostEqual(self.f[name]["bpm"], bpm, delta=2)

    def test_closest_is_the_same_groove(self):
        a = self.f["house_a"]
        ranked = sm.rank([a], {k: v for k, v in self.f.items() if k not in ("house_a", "quiet")}, 3)
        self.assertEqual(ranked[0]["path"], "house_b")
        self.assertGreater(sm.compare(a, self.f["house_b"])["rhythm"], sm.compare(a, self.f["breakbeat"])["rhythm"] + 20)
        self.assertLess(ranked[-1]["score"], 20)          # the beatless pad is far away

    def test_volume_does_not_count(self):
        self.assertGreater(min(sm.compare(self.f["house_a"], self.f["quiet"]).values()), 95)

    def test_beatless(self):
        self.assertFalse(self.f["ambient"]["beat"])
        self.assertTrue(self.f["house_a"]["beat"])

    def test_identical(self):
        self.assertTrue(all(v == 100 for v in sm.compare(self.f["house_a"], self.f["house_a"]).values()))

    def test_odd_file_names_stay_files(self):
        """A name that looks like a URL or option is still read as a local file."""
        d = Path(self.tmp.name) / "-i http:"
        d.mkdir(exist_ok=True)
        p = save(d / "x.wav", track(124, FOUR, OFF, 55))
        self.assertGreater(len(sm.decode(p, FFMPEG)), SR)

    def test_library_saves_and_redoes_changed_files(self):
        with tempfile.TemporaryDirectory() as d:
            lib = sm.Library(Path(d) / "t.db", FFMPEG, workers=2)
            bad = Path(d) / "broken.mp3"
            bad.write_text("not audio")
            calls = []
            got = lib.measurements([self.files["house_a"], str(bad)], progress=lambda n, t: calls.append(t))
            self.assertEqual(list(got), [self.files["house_a"]])     # the broken file is skipped, not fatal
            self.assertEqual(calls[-1], 2)
            calls.clear()
            lib.measurements([self.files["house_a"], str(bad)], progress=lambda n, t: calls.append(t))
            self.assertEqual(calls, [])                              # nothing analyzed twice
            self.assertGreater(min(sm.compare(got[self.files["house_a"]], self.f["house_a"]).values()), 99.9)


class CloudCatch(unittest.TestCase):
    def test_set_sound_and_ids(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            # a "set": 60 s of 124 BPM house, then 40 s nobody recognised (a pad)
            set_path = save(d / "set.wav", np.concatenate([track(124, FOUR, OFF, 55, 60), pad(40)]))
            pool = [{"path": save(d / "near.wav", track(125, FOUR, OFF, 58, 40)), "name": "Near", "where": "Downloads"},
                    {"path": save(d / "near 2.wav", track(125, FOUR, OFF, 58, 40)), "name": "NEAR", "where": "rekordbox"},
                    {"path": save(d / "far.wav", track(172, [0, 2.5], [1, 3, 3.5], 45, 40)), "name": "Far", "where": "rekordbox"},
                    {"path": save(d / "calm.wav", pad(40)), "name": "Calm", "where": "Downloads"},
                    {"path": save(d / "have.wav", track(124, FOUR, OFF, 55, 40)), "name": "Have", "where": "Downloads"}]
            entries = [{"key": "song1", "title": "Song", "artist": "DJ", "time": 0, "heard": [0, 55],
                        "have": [{"path": pool[4]["path"], "on_disk": True, "other_version": False}]},
                       {"id_gap": True, "key": "gap60", "time": 60, "end": 100}]
            setid.CTX.clear()
            setid.CTX.update(lock=threading.Lock(), jobs={}, ffmpeg=FFMPEG, sound_pool=lambda: pool,
                             sound_library=sm.Library(d / "t.db", FFMPEG, workers=2), file=d / "setid.json")
            j = {"id": "j1", "src": {"path": set_path}, "status": "done", "entries": entries}
            setid.CTX["jobs"]["j1"] = j
            setid._sound_work(j)
            s = j["sound"]
            names = [m["name"] for m in s["matches"]]
            self.assertEqual(names[0].lower(), "near")
            self.assertEqual([n.lower() for n in names].count("near"), 1)   # two copies of one song: listed once
            self.assertNotIn("Have", names)                       # already in the set: not suggested
            self.assertEqual(s["matches"][0]["like"], "DJ - Song")
            self.assertEqual(s["ids"]["gap60"][0]["name"], "Calm")

            # Show in Finder: a suggested track yes, any other path no
            app = Flask(__name__)
            app.register_blueprint(setid.bp)
            import subprocess
            from unittest import mock
            with mock.patch.object(subprocess, "run") as run:
                c = app.test_client()
                self.assertEqual(c.post("/api/setid/reveal", json={"path": pool[0]["path"]}).status_code, 200)
                self.assertEqual(c.post("/api/setid/reveal", json={"path": set_path}).status_code, 404)
                self.assertEqual(run.call_count, 1)


if __name__ == "__main__":
    unittest.main()
