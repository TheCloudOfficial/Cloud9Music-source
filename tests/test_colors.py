"""The app and its website are black, white and grey: any other color is DJ data (DESIGN.md, "Color").

Run: .venv/bin/python -m unittest tests.test_colors
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
STYLE = HTML[HTML.index("<style"):HTML.index("</style>")]
RULES = re.findall(r"([^{}]+)\{([^{}]*)\}", re.sub(r'/\*.*?\*/|url\("[^"]*"\)', "", STYLE, flags=re.S))
SCRIPTS = {p.name: p.read_text(encoding="utf-8") for p in sorted((ROOT / "static").glob("*.js"))}
# the colors these write into rekordbox and Serato are theirs, not ours
PYTHON = [p for p in sorted(ROOT.glob("*.py")) if p.name not in ("hotcues.py", "seratotags.py", "gridjobs.py")]

DATA_VARS = r"--(?:e|st|key|vocal|cue)\b[\w-]*"                     # energy, stems, key, vocals, hot cues
# the only parts of the window that may show them: energy, phrases, vocals, cues, key, stem names
DATA_PARTS = (r"^(?:\.ebar i|\.e-(?:calm|easy|groove|high|peak)|\.pstrip i\.\w+|\.vline i|\.cline i|\.gp-voc|\.t-md \.md\.key(?: \.cam)?"
              r"|\.gp-(?:ctl \.gp-)?pad\b.*|\.gp-cue-ed\b.*|\.gp-loopbadge\b.*|\[data-theme=\"light\"\] \[data-lane=\"\w+\"\])$")
CANVAS = {"#e63cc8", "rgba(255,70,70,.95)", "#ff8080", "#ffe14d", "#305aff"}   # vocals, bar 1 and its number, the snap line, one cue color
CANVAS_LINE = r"const (?:KIND|BANDS) |const rgbOf |return `rgb\("    # phrases, the waveform's own colors, a cue's color
NAMED = r"red|orange|yellow|green|blue|purple|pink|cyan|magenta|teal|navy|lime|gold|brown|violet|indigo|crimson|tomato|coral|salmon|aqua"


def colored(text):
    """Every color in the text that isn't a grey."""
    found = []
    for m in re.finditer(r"(?:#|%23)([0-9a-f]{8}|[0-9a-f]{6}|[0-9a-f]{3,4})\b|rgba?\(([^)]*)\)|hsla?\([^)]*\)", text, re.I):
        hexa, rgb = m[1], m[2]
        if hexa and len(hexa) < 5:
            hexa = "".join(c * 2 for c in hexa)
        parts = [hexa[i:i + 2].lower() for i in (0, 2, 4)] if hexa else re.split(r"[\s,/]+", rgb.strip())[:3] if rgb else ["not", "grey"]
        if len(set(parts)) > 1:
            found.append(m[0])
    return found


class Colors(unittest.TestCase):
    def test_stylesheet(self):
        off = []
        for part, body in RULES:
            for name, value in re.findall(r"([\w-]+)\s*:\s*([^;]+)", body):
                data = re.fullmatch(DATA_VARS, name) or re.search(DATA_PARTS, part.strip())
                if not data and (colored(value) or re.search(rf"(?<![\w-])(?:{NAMED})(?![\w-])", value)
                                 or re.search(rf"var\({DATA_VARS}", value)):
                    off.append(f"{part.strip()[-60:]} {{ {name}: {value.strip()[:80]} }}")
        self.assertEqual(off, [])

    def test_pictures_and_markup(self):
        pictures = "".join(re.findall(r'url\("[^"]*"\)', STYLE))
        self.assertEqual(colored(pictures + HTML[HTML.index("</style>"):].replace("&#", "")), [])

    def test_scripts_and_pages_made_in_python(self):
        off = []
        for name, text in SCRIPTS.items():
            for line in text.splitlines():
                bad = colored(line.replace("&#39;", ""))
                if name == "gridplayer.js" and (re.search(CANVAS_LINE, line) or "ctx.fillStyle" in line and set(bad) <= CANVAS):
                    continue
                off += [f"{name}: {c}" for c in bad]
        for p in PYTHON:
            off += [f"{p.name}: {c}" for c in colored(p.read_text(encoding="utf-8"))]
        self.assertEqual(off, [])

    def test_icon(self):
        tuples = re.findall(r"\((\d+), (\d+), (\d+)\)", (ROOT / "make_icon.py").read_text(encoding="utf-8"))
        self.assertTrue(tuples)
        self.assertEqual([t for t in tuples if len(set(t)) > 1 and max(map(int, t)) < 256], [])   # larger ones are points of the cloud

    @unittest.skipUnless((ROOT / "website").is_dir(), "the public source leaves the website out")
    def test_website(self):
        site, energy = ROOT / "website", {"#8cc8f2", "#4e9bdd", "#a68ef5", "#f590c4", "#ff6f61", "#6fb6ea"}
        for f in (site / "public" / "style.css", site / "home.html", site / "hub.html", site / "build.py", site / "make_images.py", site / "public" / "img" / "bank.svg"):
            self.assertEqual(set(colored(re.sub(r"&#\d+;", "", f.read_text(encoding="utf-8")))) - energy, set(), f.name)

    def test_every_variable_exists(self):
        everything = HTML + "".join(SCRIPTS.values())
        made = set(re.findall(r"(--[\w-]+)\s*:", everything)) | set(re.findall(r'setProperty\("(--[\w-]+)"', everything))
        used = set(re.findall(r"var\((--[\w-]+)", everything.replace("var(--st-${s.name})", "")))
        self.assertEqual(sorted(used - made), [])


if __name__ == "__main__":
    unittest.main()
