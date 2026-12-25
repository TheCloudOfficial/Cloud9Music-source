"""Song locations from a rekordbox XML export become plain file paths, never something ffmpeg would open as a URL.
Run: .venv/bin/python -m unittest tests.test_rekordbox_paths
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import rekordbox  # noqa: E402


class Locations(unittest.TestCase):
    def test_only_file_paths(self):
        f = rekordbox._loc_to_path
        self.assertEqual(f("file://localhost/Users/dj/My%20Song.mp3"), "/Users/dj/My Song.mp3")
        self.assertEqual(f("file:///Volumes/USB/a.mp3"), "/Volumes/USB/a.mp3")
        for bad in ("file://http://example.com/a.mp3", "file://localhostconcat:/a|/b", "https://example.com/a.mp3", ""):
            self.assertIsNone(f(bad), bad)


if __name__ == "__main__":
    unittest.main()
