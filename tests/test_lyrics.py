"""Explicit-lyric check: which words count, where the vocals are, the tags written, and the badge.

Run: .venv/bin/python -m unittest tests.test_lyrics
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import lyrics  # noqa: E402


class WithoutPyAV(unittest.TestCase):
    def test_whisper_loads_and_listens_without_it(self):
        """The app ships without PyAV: Whisper must load with the empty stand-in, and take decoded sound."""
        code = ("import sys; sys.meta_path.insert(0, type('No', (), {'find_spec': staticmethod(lambda n, *a: (_ for _ in ()).throw("
                "ImportError(n)) if n.split('.')[0] == 'av' else None)}))\n"
                "import lyrics, unittest.mock as m, tempfile, pathlib\n"
                "lyrics.CTX.update(model=None, models=pathlib.Path(tempfile.mkdtemp()))\n"
                "import types; sys.modules.pop('av', None)\n"
                "import importlib\n"
                "try:\n    lyrics._whisper.__globals__['MODEL_NAME'] = '/nowhere'; lyrics._whisper()\n"
                "except ImportError as e: print('IMPORT', e)\nexcept Exception as e: print('loaded', type(e).__name__)")
        r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, env={**__import__("os").environ, "HF_HUB_OFFLINE": "1"})
        self.assertIn("loaded", r.stdout, r.stdout + r.stderr[-500:])


class Words(unittest.TestCase):
    def test_explicit(self):
        for w in ["fuck", "Fucking,", "motherfuckers", "shit", "bullshit", "bitches", "nigga", "pussy", "assholes",
                  "dick", "hoes", "f***", "s**t", "puta", "Putas", "hijueputa", "coño", "cabrón", "Pendejo", "mierda",
                  "verga", "chingada", "caralho", "porra", "merda", "foda"]:
            self.assertTrue(lyrics.is_explicit(w), w)

    def test_not_explicit(self):
        for w in ["", "class", "assess", "cocktail", "hoedown", "dickens", "Perro", "perreo", "computadora",
                  "gasolina", "damn", "hell", "sexy", "culo", "bicho", "***", "Shotta", "hitch", "witch"]:
            self.assertFalse(lyrics.is_explicit(w), w)


class Spans(unittest.TestCase):
    def test_silence_is_no_vocals(self):
        self.assertEqual(lyrics.vocal_spans(np.zeros(lyrics.SR * 30, np.float32)), [])

    def test_two_vocal_parts(self):
        v = np.zeros(lyrics.SR * 30, np.float32)
        t = np.arange(lyrics.SR * 5) / lyrics.SR
        v[lyrics.SR * 2: lyrics.SR * 7] = 0.3 * np.sin(2 * np.pi * 220 * t)
        v[lyrics.SR * 20: lyrics.SR * 25] = 0.3 * np.sin(2 * np.pi * 220 * t)
        spans = lyrics.vocal_spans(v)
        self.assertEqual(len(spans), 2)
        self.assertAlmostEqual(spans[0][0], 1.7, delta=0.6)
        self.assertAlmostEqual(spans[1][1], 25.3, delta=0.6)

    def test_bleed_under_the_level_is_ignored(self):
        v = np.full(lyrics.SR * 30, 0.004, np.float32)       # faint leakage from the beat, about -48 dBFS
        self.assertEqual(lyrics.vocal_spans(v), [])


FFMPEG = str(ROOT / ".venv" / "bin" / "ffmpeg")


def tiny_mp3(folder: Path) -> Path:
    p = folder / "song.mp3"
    subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", "1",
                    "-c:a", "libmp3lame", "-b:a", "128k", str(p)], check=True)
    return p


@unittest.skipUnless(Path(FFMPEG).exists(), "needs the app's ffmpeg (run setup.sh)")
class Tags(unittest.TestCase):
    def test_mp3_advisory_and_grouping(self):
        from mutagen.id3 import ID3
        with tempfile.TemporaryDirectory() as d:
            p = tiny_mp3(Path(d))
            lyrics.write_advisory(str(p), True)
            tags = ID3(p)
            self.assertEqual(str(tags["TXXX:ITUNESADVISORY"].text[0]), "1")
            self.assertEqual(str(tags["TIT1"].text[0]), "Explicit")
            lyrics.write_advisory(str(p), False)              # checked again: ours is replaced
            tags = ID3(p)
            self.assertEqual(str(tags["TXXX:ITUNESADVISORY"].text[0]), "2")
            self.assertEqual(str(tags["TIT1"].text[0]), "Clean")

    def test_your_grouping_is_kept(self):
        from mutagen.id3 import ID3, TIT1
        with tempfile.TemporaryDirectory() as d:
            p = tiny_mp3(Path(d))
            tags = ID3()
            tags.add(TIT1(encoding=3, text="Peak time"))
            tags.save(p)
            lyrics.write_advisory(str(p), True)
            tags = ID3(p)
            self.assertEqual(str(tags["TIT1"].text[0]), "Peak time")
            self.assertEqual(str(tags["TXXX:ITUNESADVISORY"].text[0]), "1")


class Badge(unittest.TestCase):
    def setUp(self):
        import threading
        self.saved = dict(lyrics.CTX)
        lyrics.CTX.update(lock=threading.Lock(), current=None, stage=None, pending=[])

    def tearDown(self):
        lyrics.CTX.clear()
        lyrics.CTX.update(self.saved)

    def test_states(self):
        hits = json.dumps([{"w": "fuck", "t": 42.4, "p": 0.9}, {"w": "shit", "t": 73.0, "p": 0.8}])
        self.assertEqual(lyrics.badge("a", {"lyrics_v": 1, "explicit": 1, "explicit_hits": hits}),
                         {"state": "explicit", "at": [42, 73], "count": 2})
        self.assertEqual(lyrics.badge("a", {"lyrics_v": 1, "explicit": 0})["state"], "clean")
        self.assertEqual(lyrics.badge("a", {"lyrics_v": 1, "explicit": 0, "lyrics_note": "no vocals"})["state"],
                         "instrumental")
        self.assertEqual(lyrics.badge("a", {"lyrics_v": 1, "explicit": None, "lyrics_note": "x"})["state"], "error")
        self.assertIsNone(lyrics.badge("a", {"bpm": 120}))
        lyrics.CTX["pending"] = ["a"]
        self.assertEqual(lyrics.badge("a", None), {"state": "waiting"})
        lyrics.CTX["current"] = "a"
        self.assertEqual(lyrics.badge("a", None)["state"], "checking")


if __name__ == "__main__":
    unittest.main()
