"""Energy rating test: which songs a tester is asked to rate.

Run: .venv/bin/python -m unittest tests.test_ratetest
"""
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import ratetest  # noqa: E402


class Pick(unittest.TestCase):
    def test_three_per_genre_different_artists_small_genres_left_out(self):
        song = lambda g, a, n: {"path": f"/{g}/{a}{n}.mp3", "genre": g, "artist": a, "title": f"{a}{n}", "source": "x"}  # noqa: E731
        by = {"Techno": [song("Techno", "A", i) for i in range(5)] + [song("Techno", "B", 0), song("Techno", "C", 0)],
              "House": [song("House", "D", i) for i in range(3)],
              "Disco": [song("Disco", "E", 0), song("Disco", "F", 0)]}
        out = ratetest.pick(by, random.Random(1))
        self.assertEqual(sorted({s["genre"] for s in out}), ["House", "Techno"])      # Disco has only 2
        techno = [s for s in out if s["genre"] == "Techno"]
        self.assertEqual(len(techno), 3)
        self.assertEqual({s["artist"] for s in techno}, {"A", "B", "C"})            # one each when it can
        self.assertEqual(len([s for s in out if s["genre"] == "House"]), 3)         # same artist when it must
        self.assertEqual(sorted(s["id"] for s in out), list(range(6)))


if __name__ == "__main__":
    unittest.main()
