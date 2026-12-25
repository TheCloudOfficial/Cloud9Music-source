"""Save as one file: chosen stems layered into one file, levels kept (a plain sum).

Run: .venv/bin/python -m unittest tests.test_stems_merge
"""
import sys
import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import stems  # noqa: E402


def tone(path: Path, amp: float) -> str:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2), w.setsampwidth(2), w.setframerate(44100)
        w.writeframes((np.full((44100, 2), amp * 32767)).astype("<i2").tobytes())
    return str(path)


class Merge(unittest.TestCase):
    def test_two_stems_sum_into_one_file_named_after_them(self):
        tmp = Path(tempfile.mkdtemp())
        stems.CTX["ffmpeg"] = str(Path(sys.executable).parent / "ffmpeg")
        j = {"format": "wav", "title": "Song", "artist": "A",
             "stems": {"vocals": tone(tmp / "A - Song (Vocals).wav", 0.2), "drums": tone(tmp / "A - Song (Drums).wav", 0.3),
                       "other": tone(tmp / "A - Song (Melody).wav", 0.1)}}
        out = stems.merge(j, ["other", "vocals", "nonsense"])
        self.assertEqual(out.name, "A - Song (Vocals + Melody).wav")
        with wave.open(str(out)) as w:
            self.assertEqual(w.getsampwidth(), 3)                            # same 24-bit WAV as the stems
            raw = w.readframes(100)
        mid = int.from_bytes(raw[300:303], "little", signed=True) / 2**23
        self.assertAlmostEqual(mid, 0.3, places=3)                          # 0.2 + 0.1: summed, not averaged
        with self.assertRaises(ValueError):
            stems.merge(j, ["vocals"])


if __name__ == "__main__":
    unittest.main()
