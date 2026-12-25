"""Send to rekordbox finds a song in another folder by title, artist and length, but only when the audio is identical:
another encode starts at a slightly different point, so its beat grid would be off."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["PATH"] = f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}"      # the bundled ffmpeg, as in app.py

import beatgrid  # noqa: E402
import rbsend  # noqa: E402


class FindSong(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.mine = self.make("mine.mp3", "192k")
        self.item = {"path": self.mine, "title": "Night  Bus", "artist": "Caf\u00e9 Uno", "size": os.path.getsize(self.mine),
                     "result": {"duration": 40.0, "rb_shift": round(beatgrid.mp3_trim(self.mine), 4)}}

    def make(self, name, rate):
        out = str(self.dir / name)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=220:duration=40", "-b:a", rate, out],
                       check=True)
        return out

    def find(self, *entries, used=(), item=None):
        index = {(rbsend._norm("night bus"), rbsend._norm("CAFE\u0301 UNO")): [list(e) for e in entries]}
        return rbsend._same_song(item or self.item, index, self.dir, set(used))

    def test_the_same_audio_with_other_tags_is_found(self):
        import mutagen.id3
        copy = shutil.copy2(self.mine, self.dir / "copy.mp3")
        tags = mutagen.id3.ID3()
        tags.add(mutagen.id3.COMM(encoding=3, lang="eng", desc="", text="x" * 5000))
        tags.save(copy)
        self.assertNotEqual(os.path.getsize(copy), os.path.getsize(self.mine))
        self.assertEqual(self.find(("7", 40, str(copy), 1, None)), ("7", ""))

    def test_another_encode_is_not(self):
        cid, why = self.find(("7", 40, self.make("other.mp3", "320k"), self.item["size"], None))
        self.assertIsNone(cid)
        self.assertIn("different file", why)

    def test_another_length_or_title_is_not(self):
        self.assertIsNone(self.find(("7", 43, self.mine, 1, None))[0])
        self.assertIsNone(self.find(("7", 40, self.mine, 1, None), item=self.item | {"title": "Night Bus (Remix)"})[0])

    def test_the_copy_rekordbox_analyzed_is_picked(self):
        (self.dir / "a.DAT").write_bytes(b"x")
        self.assertEqual(self.find(("7", 40, self.mine, 1, "/gone.DAT"), ("8", 40, self.mine, 1, "/a.DAT"))[0], "8")

    def test_one_entry_is_sent_to_once(self):
        self.assertIsNone(self.find(("7", 40, self.mine, 1, None), used=["7"])[0])

    def test_a_moved_file_needs_the_same_size(self):
        gone = self.item | {"path": str(self.dir / "gone.mp3")}
        self.assertEqual(self.find(("7", 40, self.mine, self.item["size"], None), item=gone)[0], "7")
        cid, why = self.find(("7", 40, self.mine, 1, None), item=gone)
        self.assertIsNone(cid)
        self.assertIn("moved", why)

    def noise(self, name, seed=1, delay=0, *args):
        out = str(self.dir / name)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"anoisesrc=seed={seed}:duration=60:color=pink",
                        "-af", f"adelay={delay}", *args, out], check=True)
        return rbsend._opening(out)

    def test_where_a_recording_starts_in_another_file(self):
        a = self.noise("a.wav")
        self.assertAlmostEqual(rbsend._offset(a, self.noise("b.mp3", 1, 46, "-b:a", "128k")), 0.046, delta=0.002)
        self.assertAlmostEqual(rbsend._offset(self.noise("c.wav", 1, 300), a), -0.3, delta=0.002)
        self.assertEqual(rbsend._offset(a, a), 0)

    def test_another_recording_or_a_loop_has_no_offset(self):
        a = self.noise("a.wav")
        self.assertIsNone(rbsend._offset(a, self.noise("b.wav", 2)))
        self.assertIsNone(rbsend._offset(a, a * 0))
        self.assertIsNone(rbsend._offset(a, a[:1000]))
        self.assertIsNone(rbsend._offset(a, self.noise("c.wav", 1, 1875)))          # a bar away is not the same start


if __name__ == "__main__":
    unittest.main()
