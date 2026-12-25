"""Turns the user guide's and patch notes' HTML exports into the app's own help pages (static/help.html, news.html).

Run after either changes: .venv/bin/python make_help.py <guide export> <patch notes export>
Each export is the HTML file itself, or the saved answer of the docs export that carries it. Keeps the words, headings,
lists and tables; leaves out the byline, pictures and anything that only works in the docs.
"""
import base64
import html
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

KEEP = {"p", "strong", "em", "ul", "ol", "li", "table", "thead", "tbody", "tr", "th", "td", "h2", "h3", "code"}
DROP = {"figure", "h1", "time", "script", "style"}


class Clean(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in DROP:
            self.skip += 1
        elif not self.skip and tag in KEEP:
            i = dict(attrs).get("id") if tag in ("h2", "h3") else None
            self.out.append(f'<{tag} id="help-{html.escape(i)}">' if i else f"<{tag}>")

    def handle_endtag(self, tag):
        if tag in DROP:
            self.skip -= 1
        elif not self.skip and tag in KEEP:
            self.out.append(f"</{tag}>")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(html.escape(data, quote=False))


def clean(text: str) -> str:
    text = re.sub(r"<p>\s*<time.*?</p>", "", text, count=1, flags=re.S)      # date and author
    text = re.sub(r"<p>[^<]*What.s new[^<]*<a.*?</p>", "", text, count=1, flags=re.S)   # a link to the other page
    c = Clean()
    c.feed(text)
    c.close()
    return re.sub(r"\n\s*\n+", "\n", "".join(c.out)).strip() + "\n"


def read(path: str) -> str:
    raw = Path(path).read_text(encoding="utf-8")
    m = re.search(r'bytes_b64\\?":\s*\\?"([^"\\]+)', raw)
    return base64.b64decode(m.group(1)).decode("utf-8") if m else raw


if __name__ == "__main__":
    for src, name in zip(sys.argv[1:3], ("help.html", "news.html")):
        page = clean(read(src))
        assert "<h2" in page and "u_" not in page, f"{src}: that doesn't look like the guide's export"
        (Path(__file__).parent / "static" / name).write_text(page, encoding="utf-8")
        print(name, len(page))
