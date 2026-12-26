"""Writes the app's Acknowledgements (static/credits.html) and the license texts (static/licenses.html) from what the
last build really put in the app, so a part that's added or dropped shows up by itself.

Run after ./build_app.sh when the parts changed: .venv/bin/python make_credits.py
Texts that don't come with the packages are in licenses/ (<name>.txt, or <name>__1.txt and up), from each project's own
page. It stops if the app holds a library that isn't listed here, and ends with the parts that still have no text.
"""
import ast
import html
import importlib.metadata as md
import os
import re
import sys
from pathlib import Path

from appupdate import REPO

ROOT = Path(__file__).resolve().parent
APP = ROOT / "dist" / "Cloud9Music.app" / "Contents"
TEXT = re.compile(r"LICEN|COPYING|NOTICE", re.I)

# Not Python packages: (name, license, home, license text here or None)
MODELS = [
    ("Hybrid Transformer Demucs (htdemucs), stem separation", "No clear license. Its author says it's for scientific use", "https://github.com/adefossez/demucs", None),
    ("PANNs Cnn10, genres from sound (Kong, Cao, Iqbal, Wang, Wang, Plumbley, 2020)", "CC BY 4.0", "https://zenodo.org/records/3987831", ROOT / "models/genre/CREDITS.txt"),
    ("AudioSet class names (Google)", "CC BY 4.0", "https://research.google.com/audioset/", None),
    ("Whisper small, lyrics (OpenAI). Downloaded the first time lyrics are checked", "MIT", "https://github.com/openai/whisper", None),
    ("Lilita One, the headings' font (Juan Montoreano)", "SIL Open Font License 1.1", "https://fonts.google.com/specimen/Lilita+One", ROOT / "static/fonts/LilitaOne-OFL.txt"),
]
PROGRAMS = [
    ("Python", "PSF License 2.0", "https://www.python.org", Path(sys.base_prefix) / "lib/python3.12/LICENSE.txt"),
    ("FFmpeg", "GPL 3.0 or later, as built", "https://ffmpeg.org", None),
    ("Deno", "MIT", "https://deno.com", "deno"),
]
# The audio, video and system libraries inside FFmpeg, Essentia, PyTorch and Python.
# file name starts -> (name, license, home)
NATIVE = {
    "libavcodec libavdevice libavfilter libavformat libavutil libswresample libswscale": ("FFmpeg libraries", "GPL 3.0 or later, as built", "https://ffmpeg.org"),
    "libx264": ("x264", "GPL 2.0 or later", "https://www.videolan.org/developers/x264.html"),
    "libx265": ("x265", "GPL 2.0 or later", "https://www.x265.org"),
    "libfftw3f": ("FFTW", "GPL 2.0 or later", "https://www.fftw.org"),
    "libmp3lame": ("LAME", "LGPL 2.0 or later", "https://lame.sourceforge.io"),
    "libchromaprint": ("Chromaprint", "LGPL 2.1 or later", "https://acoustid.org/chromaprint"),
    "libtag": ("TagLib", "LGPL 2.1 or MPL 1.1", "https://taglib.org"),
    "libSDL": ("SDL", "LGPL 2.1 or later (SDL 1.2)", "https://www.libsdl.org"),
    "librtmp": ("librtmp", "LGPL 2.1 or later", "https://rtmpdump.mplayerhq.hu"),
    "libglib": ("GLib", "LGPL 2.1 or later", "https://gitlab.gnome.org/GNOME/glib"),
    "libintl": ("GNU gettext (libintl)", "LGPL 2.1 or later", "https://www.gnu.org/software/gettext/"),
    "libfribidi": ("FriBidi", "LGPL 2.1 or later", "https://github.com/fribidi/fribidi"),
    "libgraphite2": ("Graphite2", "LGPL 2.1 or later, MPL or GPL", "https://github.com/silnrsi/graphite"),
    "libvpx": ("libvpx", "BSD 3-Clause", "https://www.webmproject.org/code/"),
    "libass": ("libass", "ISC", "https://github.com/libass/libass"),
    "libfreetype": ("FreeType", "FreeType License or GPL 2.0", "https://freetype.org"),
    "libharfbuzz": ("HarfBuzz", "MIT", "https://harfbuzz.github.io"),
    "libfontconfig": ("Fontconfig", "MIT", "https://www.freedesktop.org/wiki/Software/fontconfig/"),
    "libunibreak": ("libunibreak", "zlib", "https://github.com/adah1972/libunibreak"),
    "libpng16": ("libpng", "PNG Reference Library License 2", "http://www.libpng.org"),
    "libopus": ("Opus", "BSD 3-Clause", "https://opus-codec.org"),
    "libogg libvorbis libvorbisenc libtheoradec libtheoraenc libspeex": ("Ogg, Vorbis, Theora and Speex", "BSD 3-Clause", "https://xiph.org"),
    "libopencore-amrnb libopencore-amrwb libvo-aacenc": ("OpenCORE AMR and VisualOn AAC", "Apache 2.0", "https://sourceforge.net/projects/opencore-amr/"),
    "libsamplerate": ("libsamplerate", "BSD 2-Clause", "https://libsndfile.github.io/libsamplerate/"),
    "libsnappy": ("Snappy", "BSD 3-Clause", "https://github.com/google/snappy"),
    "libpcre2": ("PCRE2", "BSD 3-Clause", "https://www.pcre.org"),
    "liblzma": ("XZ Utils (liblzma)", "0BSD", "https://tukaani.org/xz/"),
    "libyaml": ("libyaml", "MIT", "https://github.com/yaml/libyaml"),
    "libcrypto libssl": ("OpenSSL", "Apache 2.0", "https://www.openssl.org"),
    "libomp": ("LLVM OpenMP", "Apache 2.0 with LLVM exceptions", "https://openmp.llvm.org"),
}
OWN = "libessentia libctranslate2 libtorch libtorch_cpu libtorch_python libc10 libshm libpython3.12 libpython3 libpython".split()   # come with their package
# Only inside the ffmpeg program itself (see `ffmpeg -version`)
IN_FFMPEG = [
    ("dav1d", "BSD 2-Clause", "https://code.videolan.org/videolan/dav1d"), ("SVT-AV1", "BSD 3-Clause Clear", "https://gitlab.com/AOMediaCodec/SVT-AV1"),
    ("VMAF", "BSD 2-Clause plus patent grant", "https://github.com/Netflix/vmaf"), ("libwebp", "BSD 3-Clause", "https://developers.google.com/speed/webp"),
    ("libaom", "BSD 2-Clause", "https://aomedia.googlesource.com/aom/"), ("rav1e", "BSD 2-Clause", "https://github.com/xiph/rav1e"),
    ("VVenC", "BSD 3-Clause Clear", "https://github.com/fraunhoferhhi/vvenc"), ("OpenH264", "BSD 2-Clause", "https://www.openh264.org"),
    ("OpenJPEG", "BSD 2-Clause", "https://www.openjpeg.org"), ("zimg", "WTFPL", "https://github.com/sekrit-twc/zimg"),
    ("ZVBI", "GPL 2.0 or later", "https://zapping.sourceforge.net/ZVBI/"), ("SRT", "MPL 2.0", "https://github.com/Haivision/srt"),
    ("libbluray", "LGPL 2.1 or later", "https://www.videolan.org/developers/libbluray.html"),
    ("libklvanc", "LGPL 2.1 or later", "https://github.com/stoth68000/libklvanc"), ("libxml2", "MIT", "https://gitlab.gnome.org/GNOME/libxml2"),
]


def bundled() -> list:
    """The Python packages that are in the app: their modules are in its archive or its folders."""
    toc = ast.literal_eval((ROOT / "build/pyinstaller/Cloud9Music/PYZ-00.toc").read_text())
    names = {x[0].split(".")[0] for x in toc[1]} | set(os.listdir(APP / "Resources/pylib"))
    names |= {re.split(r"[.\-]", f)[0] for d in ("Frameworks", "Resources") for f in os.listdir(APP / d)}
    dists = {d for mod, ds in md.packages_distributions().items() if mod in names and not mod.startswith("__") for d in ds}
    return [md.distribution(n) for n in sorted(dists, key=str.lower)]


def license_of(d) -> str:
    said = d.metadata.get("License-Expression") or (d.metadata.get("License") or "").split("\n")[0]
    found = [c.split(" :: ")[-1] for c in d.metadata.get_all("Classifier") or [] if c.startswith("License :: OSI Approved ::")]
    text = said if 0 < len(said) < 160 else " or ".join(found)
    return text or {"sphn": "Apache 2.0"}[d.metadata["Name"]]      # says it only in its license file


def home_of(d) -> str:
    urls = dict(u.split(", ", 1) for u in d.metadata.get_all("Project-URL") or [])
    best = next((v for k, v in urls.items() if re.search(r"home|source|repo|github", k, re.I)), None)
    return best or d.metadata.get("Home-page") or f"https://pypi.org/project/{d.metadata['Name']}/"


def texts_of(d) -> str:
    files = [f for f in d.files or [] if TEXT.search(f.name) and not f.name.endswith((".py", ".pyc"))]
    return "\n\n".join(Path(d.locate_file(f)).read_text(errors="replace").strip() for f in files if Path(d.locate_file(f)).is_file())


def kept(name) -> str:
    """The text saved in licenses/ for this part."""
    files = sorted(f for f in (ROOT / "licenses").glob("*.txt") if f.stem.split("__")[0] == name)
    return "\n\n".join(f.read_text(errors="replace").strip() for f in files)


def table(rows) -> str:
    return "<table><thead><tr><th>Part</th><th>License</th></tr></thead><tbody>" + "".join(
        f'<tr><td><a href="{html.escape(url)}" target="_blank" rel="noreferrer">{html.escape(name)}</a></td><td>{html.escape(lic)}</td></tr>'
        for name, lic, url in rows) + "</tbody></table>\n"


def main() -> None:
    known = {n: v for names, v in NATIVE.items() for n in names.split()}
    native, texts, missing = {}, [], []
    for f in sorted(os.listdir(APP / "Frameworks")):
        if f.endswith(".dylib"):
            stem = re.split(r"[.\-]\d|\.dylib", f)[0]
            if stem in OWN:
                continue
            if not (hit := known.get(stem)):
                sys.exit(f"{f} is in the app but not listed in make_credits.py: add it with its license.")
            native[hit[0]] = hit
    packages = bundled()
    for name, lic, url, text in MODELS + PROGRAMS:
        text = texts_of(md.distribution(text)) if isinstance(text, str) else text.read_text(errors="replace") if text else kept(name.split(",")[0])
        texts.append((name.split(",")[0], text)) if text else missing.append(name.split(",")[0])
    for d in packages:
        t = texts_of(d) or kept(d.metadata["Name"])
        texts.append((d.metadata["Name"], t)) if t else missing.append(d.metadata["Name"])
    for name in sorted([*native, *[n for n, _, _ in IN_FFMPEG]], key=str.lower):
        t = kept(name)
        texts.append((name, t)) if t else missing.append(name)

    page = ("<p>Cloud9Music stands on the work of many people who share theirs. Thank you.</p>\n"
            f'<p>Cloud9Music itself is free software under the GNU AGPL 3.0. <a href="https://github.com/{REPO}" target="_blank" rel="noreferrer">See its source code</a>, '
            "which also lists where the source of the parts below is.</p>\n"
            '<p><a href="/static/licenses.html" target="_blank">Read the license texts</a></p>\n'
            '<h2 id="help-models">Models and font</h2>\n' + table([m[:3] for m in MODELS])
            + '<h2 id="help-programs">Programs</h2>\n' + table([p[:3] for p in PROGRAMS])
            + '<h2 id="help-packages">Python packages</h2>\n' + table([(d.metadata["Name"], license_of(d), home_of(d)) for d in packages])
            + '<h2 id="help-libraries">Audio, video and system libraries</h2>\n<p>These come inside the parts above.</p>\n'
            + table(sorted([*native.values(), *IN_FFMPEG], key=lambda r: r[0].lower()))
            + '<h2 id="help-names">Names</h2>\n<p>rekordbox, Serato, Beatport, YouTube, SoundCloud, Spotify, Apple Music, Shazam and other names belong to '
              "their owners. Cloud9Music isn't made or endorsed by any of them.</p>\n")
    (ROOT / "static/credits.html").write_text(page, encoding="utf-8")
    (ROOT / "static/licenses.html").write_text(
        '<!doctype html>\n<html lang="en"><meta charset="utf-8"><title>Cloud9Music: license texts</title>\n<h1>License texts</h1>\n<ul>'
        + "".join(f'<li><a href="#t{i}">{html.escape(n)}</a></li>' for i, (n, _) in enumerate(texts)) + "</ul>\n"
        + "".join(f'<h2 id="t{i}">{html.escape(n)}</h2>\n<pre>{html.escape(t)}</pre>\n' for i, (n, t) in enumerate(texts)) + "</html>\n",
        encoding="utf-8")
    print(f"{len(packages)} packages, {len(native) + len(IN_FFMPEG)} libraries, {len(texts)} license texts")
    print("Still no license text for:", ", ".join(missing) or "none")


if __name__ == "__main__":
    main()
