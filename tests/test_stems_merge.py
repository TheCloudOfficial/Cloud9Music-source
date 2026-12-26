"""Save as one file: chosen stems layered into one file, levels kept (a plain sum).

Run: .venv/bin/python -m unittest tests.test_stems_merge
"""
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

import numpy as np
from flask import Flask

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
        stems.CTX.update(ffmpeg=str(Path(sys.executable).parent / "ffmpeg"), out_root=tmp)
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

    def test_a_list_from_a_restored_backup_only_reaches_the_stems_folder(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "Stems").mkdir(), (tmp / "elsewhere").mkdir()
        away = {k: tone(tmp / "elsewhere" / f"A - Song ({n}).wav", 0.2) for k, n in (("vocals", "Vocals"), ("drums", "Drums"))}
        (tmp / "Stems" / "link").symlink_to(tmp / "elsewhere")
        linked = {k: str(tmp / "Stems" / "link" / Path(p).name) for k, p in away.items()}
        up = {k: f"{tmp}/Stems/../elsewhere/{Path(p).name}" for k, p in away.items()}
        mine = tone(tmp / "Stems" / "A - Song (Vocals).wav", 0.2)
        web = Flask("t")
        web.register_blueprint(stems.bp, name="stems_test")
        ask = web.test_client().get
        with mock.patch.dict(stems.CTX, ffmpeg=str(Path(sys.executable).parent / "ffmpeg"), out_root=tmp / "Stems", jobs={}):
            for bad in (away, linked, up):
                j = stems.CTX["jobs"]["a"] = {"format": "wav", "stems": bad}
                self.assertEqual(ask("/api/stems/a/audio/vocals").status_code, 404)
                with self.assertRaises(ValueError):
                    stems.merge(j, ["vocals", "drums"])
            self.assertEqual(len(list((tmp / "elsewhere").iterdir())), 2)      # nothing written there
            j["stems"] = {"vocals": mine}
            r = ask("/api/stems/a/audio/vocals")
            self.assertEqual((r.status_code, len(r.data)), (200, Path(mine).stat().st_size))
            r.close()


if __name__ == "__main__":
    unittest.main()
