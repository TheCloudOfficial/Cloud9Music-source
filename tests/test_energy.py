"""Energy is corrected per genre when a download's row is read; the database keeps the raw v3 score.

Run: .venv/bin/python -m unittest tests.test_energy
"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import analysis  # noqa: E402
import energy_model as m  # noqa: E402


class PerGenre(unittest.TestCase):
    def test_genres_sit_where_you_rated_them(self):
        self.assertEqual(m.genre_group("Afro House"), "Afro House")
        self.assertEqual(m.genre_group("big room"), "Electro House")
        self.assertIsNone(m.genre_group("Electronic"))
        self.assertGreater(m.calibrated(6, "Electro House"), m.calibrated(6, "Deep House") + 1)   # 7.8 vs 5.2 on average
        self.assertEqual(m.calibrated(6, "Electronic"), m.calibrated(6, None))                   # no group: shared
        self.assertIsNone(m.calibrated(None, "House"))
        for g in list(m.GENRE_CAL) + [None]:
            for v in (0, 5, 12):
                self.assertTrue(1 <= m.calibrated(v, g) <= 10)

    def test_the_store_keeps_raw_v3_and_reads_it_corrected(self):
        with tempfile.TemporaryDirectory() as d:
            s = analysis.Store(Path(d) / "c.db")
            s.put({"path": "/x.mp3", "size": 1, "mtime": 1, "title": "x", "artist": "", "genre": "Deep House",
                   "genre_source": "tag", "bpm": 122, "key": None, "camelot": None, "energy": 6.0, "duration": 300,
                   "analyzed_at": 1, "error": None, "energy_v": m.VERSION})
            self.assertEqual(s.get("/x.mp3")["energy"], m.calibrated(6.0, "Deep House"))
            s.update("/x.mp3", genre="Electro House")                       # a genre filled in later
            self.assertEqual(s.get("/x.mp3")["energy"], m.calibrated(6.0, "Electro House"))
            with s._db() as db:
                self.assertEqual(db.execute("SELECT energy FROM tracks").fetchone()[0], 6.0)   # raw, untouched


if __name__ == "__main__":
    unittest.main()
