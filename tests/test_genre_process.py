"""The genre network runs outside the app: PyTorch aborting while it loads must not close Cloud9Music.

Run: .venv/bin/python -m unittest tests.test_genre_process
"""
import os
import sys
import tempfile
import threading
import unittest
import wave
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import analysis  # noqa: E402
import genres  # noqa: E402
import gridjobs  # noqa: E402

MODEL = ROOT / "models" / "genre"


class GenreProcess(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        with mock.patch.object(threading.Thread, "start"):       # not its background threads
            self.g = genres.GenreService(analysis.Store(self.dir / "c.db"), MODEL, str(ROOT / ".venv/bin/ffmpeg"),
                                         lambda: (None, {}))
        self.addCleanup(lambda: self.g.proc and self.g.proc.shutdown())

    def test_a_native_crash_stays_out_of_the_app_and_isnt_repeated(self):
        with self.assertRaises(BrokenProcessPool):
            self.g._apart(os.abort)
        first = self.g.proc
        with self.assertRaises(RuntimeError):
            self.g._apart(os.getpid)
        self.assertIs(self.g.proc, first)

    @unittest.skipUnless((MODEL / "Cnn10.safetensors").exists(), "run setup.sh for the genre model")
    def test_the_model_opens_and_never_loads_torch_in_the_app(self):
        song = self.dir / "a.wav"
        with wave.open(str(song), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(32000)
            w.writeframes((np.sin(np.arange(32000 * 12) / 20) * 9000).astype("<i2").tobytes())
        before = "torch" in sys.modules
        vec, styles = self.g._fp(str(song), 12)
        self.assertEqual(vec.shape, (512,))
        self.assertTrue(styles)
        self.assertEqual("torch" in sys.modules, before)


class OnePool(unittest.TestCase):
    def test_songs_arriving_together_share_one_pool(self):
        d = Path(tempfile.mkdtemp())
        for mod, make, use in (
                (analysis, lambda: analysis.Analyzer(analysis.Store(d / "a.db"), 4), lambda a: a._analyze("x")),
                (gridjobs, lambda: gridjobs.Batches(gridjobs.GridStore(d / "g.db"), 4), lambda b: b._analyze("x", {}))):
            gate = threading.Barrier(4)

            def pool(*_a, **_k):
                threading.Event().wait(.05)                      # long enough for the others to get here
                return mock.MagicMock()
            with self.subTest(mod.__name__), mock.patch.object(mod, "ProcessPoolExecutor", side_effect=pool) as made:
                a = make()
                ts = [threading.Thread(target=lambda: (gate.wait(), use(a))) for _ in range(4)]
                [t.start() for t in ts], [t.join() for t in ts]
                self.assertEqual(made.call_count, 1)


if __name__ == "__main__":
    unittest.main()
