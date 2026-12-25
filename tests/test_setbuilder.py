"""The set builder counts only the part of each song you'll play, and fills the length you asked for.

Run: .venv/bin/python -m unittest tests.test_setbuilder
"""
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import setbuilder as sb  # noqa: E402


class PlayTime(unittest.TestCase):
    def test_shares(self):
        song = {"duration": 300, "genre": "House"}
        self.assertEqual(sb.play_time(song, {"play": "full"}), 300)
        self.assertEqual(sb.play_time(song, {"play": "half"}), 150)
        self.assertEqual(sb.play_time(song, {"play": "quarter"}), 75)
        self.assertEqual(sb.play_time({"duration": 120}, {"play": "quarter"}), sb.MIN_PLAY)   # never under ~45 s
        self.assertEqual(sb.play_time({"duration": 30}, {"play": "quarter"}), 30)            # never over the song
        self.assertEqual(sb.play_time({"duration": 0}, {"play": "full"}), 0)

    def test_auto_adjusts_for_length(self):
        mid = sb.play_time({"duration": 300, "genre": "House"}, {"play": "auto"})
        self.assertAlmostEqual(mid, 300 * sb.AUTO_SHARE, delta=0.1)
        self.assertLess(sb.play_time({"duration": 420}, {}) / 420, mid / 300)    # extended mixes: less of it
        self.assertGreater(sb.play_time({"duration": 170}, {}) / 170, mid / 300)  # short edits: more of it


class Build(unittest.TestCase):
    def setUp(self):
        r = random.Random(1)
        keys = ["8A", "9A", "8B", "7A", "10A", "9B"]
        self.downloads = [{"path": f"/x/{i}.mp3", "artist": f"A{i}", "title": f"T{i}", "bpm": 124 + r.random() * 4,
                           "duration": 300 + r.randint(-60, 90), "genre": "House", "camelot": keys[i % 6],
                           "energy": 5 + r.random() * 3} for i in range(150)]

    def make(self, play):
        return sb.build({"minutes": 60, "play": play, "genres": ["House"], "library_share": 0},
                        self.downloads, None, seed=1)

    def test_fills_the_length_with_played_time(self):
        counts = {}
        for play in ("full", "auto", "quarter"):
            out = self.make(play)
            spec, tracks = out["spec"], out["tracks"]
            counts[play] = len(tracks)
            self.assertGreaterEqual(out["total"], spec["target_min"] * 60, play)
            self.assertLessEqual(out["total"], spec["target_max"] * 60, play)
            self.assertAlmostEqual(out["total"], sum(t["play"] for t in tracks), delta=1)
            self.assertEqual(len({t["uid"] for t in tracks}), len(tracks))           # no song twice
            for t in tracks:
                self.assertEqual(t["play"], sb.play_time(t, spec))
        self.assertLess(counts["full"], counts["auto"])
        self.assertLess(counts["auto"], counts["quarter"])                          # playing less needs more songs

    def test_sequence_starts_add_up(self):
        tracks = self.make("half")["tracks"]
        seq = sb.sequence(tracks)
        for a, b in zip(seq["tracks"], seq["tracks"][1:]):
            self.assertAlmostEqual(b["start"] - a["start"], a["play"], delta=0.01)


class FolderSet(unittest.TestCase):
    def test_every_folder_song_is_used_and_ideas_come_from_the_library(self):
        from types import SimpleNamespace
        r = random.Random(2)
        keys = ["8A", "9A", "8B", "7A", "10A", "9B"]
        folder = [{"path": f"/f/{i}.mp3", "artist": f"F{i}", "title": f"S{i}", "bpm": b, "duration": 300,
                   "genre": "House", "camelot": keys[i % 6], "energy": 4 + i * 0.4}
                  for i, b in enumerate([118, 122, 124, 124, 125, 126, 126, 127, 128, 130, 132, 135])]
        lib = SimpleNamespace(playlists=[], tracks=[
            {"id": str(i), "artist": f"L{i}", "title": f"T{i}", "bpm": 120 + r.random() * 12, "duration": 330,
             "genre": "House", "camelot": keys[i % 6], "energy": 3 + r.random() * 6, "on_disk": True,
             "path": f"/lib/{i}.mp3", "playcount": 1, "rating": 0, "source": "rekordbox"} for i in range(300)])
        out = sb.build({"minutes": 30, "folder": "/f", "library_share": 40, "genres": ["House"]}, folder, lib, seed=1)
        self.assertEqual(sorted(t["path"] for t in out["tracks"]), sorted(f["path"] for f in folder))   # all 12, even 118 and 135
        bpms = [t["bpm"] for t in out["tracks"]]
        self.assertLessEqual(max(abs(a - b) / a for a, b in zip(bpms, bpms[1:])), 0.04)   # no tempo jump over 4%
        self.assertTrue(out["suggestions"])
        self.assertTrue(all(x["track"]["source"] != "download" for x in out["suggestions"]))   # ideas: from the library


class Keys(unittest.TestCase):
    setUp = Build.setUp

    """Keys to use, keys to leave out: for your downloads and for rekordbox's tracks alike."""
    def keys_of(self, **req):
        from types import SimpleNamespace
        lib = SimpleNamespace(playlists=[], tracks=[dict(d, id=str(i), source="rekordbox", on_disk=True, artist=f"L{i}")
                                                    for i, d in enumerate(self.downloads)])
        self.downloads[0]["camelot"] = lib.tracks[1]["camelot"] = None            # a song whose key isn't known
        out = sb.build({"minutes": 60, "genres": ["House"], "library_share": 50} | req, self.downloads, lib, seed=1)
        self.assertTrue(out["stats"]["downloads"] and out["stats"]["library"])
        return {t["camelot"] for t in out["tracks"] + [s["track"] for s in out["suggestions"]]}

    def test_picked_and_left_out(self):
        self.assertEqual(self.keys_of(keys=["8A", "9A"]), {"8A", "9A"})
        self.assertFalse({"8B", "10A"} & self.keys_of(exclude_keys=["8B", "10A"]))
        self.assertEqual(sb.parse_request({"keys": ["8A", "junk", "8a", None, 5]}, [])["keys"], ["8A"])

    def test_unknown_key(self):
        spec = {"keys": [], "exclude_keys": ["8A"]}
        self.assertTrue(sb._key_ok({"camelot": None}, spec))
        self.assertFalse(sb._key_ok({"camelot": None}, spec | {"keys": ["9A"]}))


class AddedByHand(unittest.TestCase):
    def test_goes_where_it_mixes_best(self):
        order = [{"uid": str(i), "camelot": k, "bpm": b, "energy": e, "duration": 300, "source": "download", "on_disk": True}
                 for i, (k, b, e) in enumerate([("8A", 122, 5), ("9A", 123, 5), ("3B", 126, 8), ("4B", 127, 8)])]
        spec = {"bpm_range": [120, 128], "play": "half", "preset": "peak"}
        new = sb.hand_pick({"id": "7", "title": "x", "camelot": "3B", "bpm": 127, "duration": 200, "source": "rekordbox",
                            "on_disk": True}, "r:7", spec, [])
        self.assertIn(sb.best_spot(order, new), (2, 3, 4))
        self.assertEqual((new["origin"], new["play"], new["energy_estimated"]), ("rekordbox", 100, True))
        self.assertEqual(sb.best_spot([], new), 0)

    def test_song_with_no_bpm_or_key(self):
        a = {"uid": "a", "camelot": "8A", "bpm": 124, "duration": 300, "source": "download", "on_disk": True, "energy": 6}
        new = sb.hand_pick({"path": "/x.mp3", "title": "x", "camelot": None, "bpm": None, "duration": None}, "d:/x.mp3", {}, [])
        seq = sb.sequence([a, new, a])
        self.assertNotIn("BPM", seq["tracks"][1]["transition"])
        self.assertIn(sb.best_spot([a, a], new), (0, 1, 2))


if __name__ == "__main__":
    unittest.main()
