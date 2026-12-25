"""Every padding, margin, gap and corner in the stylesheet is one of DESIGN.md's steps.

Run: .venv/bin/python -m unittest tests.test_design_steps
"""
import re
import unittest
from pathlib import Path

HTML = (Path(__file__).resolve().parent.parent / "static" / "index.html").read_text(encoding="utf-8")
SPACES = {0, 1, 2, 4, 6, 8, 12, 16, 20, 24, 32}      # over 32: room kept free under a list or the player
CORNERS = {0, 4, 8, 12, 16, 24, 999}


class Steps(unittest.TestCase):
    def off(self, props, allowed, limit):
        css = HTML[HTML.index("<style"):HTML.index("</style>")]
        return [line.strip()[:120] for line in css.splitlines() if "optical:" not in line
                for value in re.findall(rf"(?<![\w-])(?:{props}):([^;}}]+)", line)
                for n in re.findall(r"(?<![\w.(])(\d+)px", value) if int(n) not in allowed and int(n) <= limit]

    def test_spacing(self):
        self.assertEqual(self.off(r"(?:padding|margin)(?:-[a-z]+)*|(?:row-|column-)?gap", SPACES, 32), [])

    def test_corners(self):
        self.assertEqual(self.off(r"border-(?:[a-z]+-)*radius", CORNERS, 10 ** 6), [])


if __name__ == "__main__":
    unittest.main()
