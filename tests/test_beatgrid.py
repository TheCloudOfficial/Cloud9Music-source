"""The Analyze & Prep engine runs end to end on a track and finds its tempo.

Run: .venv/bin/python -m unittest tests.test_beatgrid
"""
import sys
import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import beatgrid  # noqa: E402

SR, BPM, SECONDS = 44100, 124.0, 40


def four_on_the_floor(path: Path) -> None:
    """A kick on every beat (louder on beat 1) and a hi-hat between, at 124 BPM."""
    t = np.arange(int(SR * 0.25)) / SR
    kick = np.sin(2 * np.pi * (50 + 120 * np.exp(-t * 40)) * t) * np.exp(-t * 12)
    hat = np.random.default_rng(0).normal(0, 1, int(SR * 0.04)) * np.exp(-np.arange(int(SR * 0.04)) / SR * 90)
    out = np.zeros(SR * SECONDS)
    beat = 60 / BPM
    for i in range(int(SECONDS / beat)):
        a = int((0.5 + i * beat) * SR)
        k = kick * (1.0 if i % 4 == 0 else 0.8)
        out[a:a + len(k)] += k[:len(out) - a]
        h = a + int(beat / 2 * SR)
        out[h:h + len(hat)] += 0.15 * hat[:max(0, len(out) - h)]
    pcm = (np.clip(out, -1, 1) * 32000).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(SR)
        w.writeframes(pcm.tobytes())


class Analyze(unittest.TestCase):
    def test_every_option_runs_and_the_tempo_is_found(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "kick.wav"
            four_on_the_floor(path)
            for mode in ("normal", "electronic"):
                r = beatgrid.analyze(str(path), {"mode": mode, "bpm_grid": True, "phrase": True, "vocal": True,
                                                 "key": True, "energy": True, "high_precision": True})
                self.assertAlmostEqual(r["bpm"], BPM, delta=0.5, msg=mode)
                self.assertTrue(r.get("sections"), mode)
                self.assertIsNotNone(r.get("downbeat"), mode)


if __name__ == "__main__":
    unittest.main()
