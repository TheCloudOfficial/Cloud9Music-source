"""What VoiceOver and keyboard users need from the app: found with VoiceOver on, easy to undo by accident.

Run: .venv/bin/python -m unittest tests.test_voiceover
"""
import re
import unittest
from pathlib import Path
from unittest import mock

import mediain

ROOT = Path(__file__).resolve().parent.parent
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")


class VoiceOver(unittest.TestCase):
    def test_hidden_parts_with_a_dropdown_are_not_display_none(self):
        rule = re.search(r"main > section\[hidden\], ([^{]*)\{([^}]*)\}", HTML)
        self.assertIn("#settings:not(.open)", rule[1])
        self.assertIn("#tab-analyze [hidden]:has(select)", rule[1])
        self.assertIn("display: block", rule[2])
        self.assertIn("content-visibility: hidden", rule[2])
        self.assertNotRegex(HTML, r"#settings \{[^}]*display: none")

    def test_closed_windows_are_not_listed(self):
        self.assertRegex(HTML, r"\.rt:not\(\[open\]\) \{ visibility: hidden; \}")

    def test_the_page_is_in_the_window_before_it_loads(self):
        code = (ROOT / "desktop.py").read_text()
        self.assertIn("window.events.shown += lambda: _attach_page(window)", code)

    def test_messages_are_read_out(self):
        for box in ("msg", "an-msg", "st-msg", "si-msg"):
            self.assertRegex(HTML, rf'id="{box}" role="status"')

    def test_file_windows_take_the_keyboard(self):
        with mock.patch.object(mediain.subprocess, "run") as run:
            mediain.chooser("choose folder", "a name")
        args = run.call_args[0][0]
        self.assertIn("activateIgnoringOtherApps:true", args[2])
        self.assertEqual(args[3:], ["a name"])                       # never part of the script
        for f in ("app.py", "analyze_tab.py"):
            self.assertNotIn("osascript", (ROOT / f).read_text())

    def test_escape_closes_help_from_its_search_box(self):
        self.assertIn('e.key === "Escape" && !q.value', (ROOT / "static" / "help.js").read_text())


if __name__ == "__main__":
    unittest.main()
