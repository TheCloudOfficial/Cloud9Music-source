"""Standalone macOS app entry point: runs the server inside the app and shows it in a native window.

Built into "Cloud9Music.app" by build_app.sh (PyInstaller). Everything it needs is inside
the bundle: Python, yt-dlp, ffmpeg and deno. Settings and yt-dlp updates live in
~/Library/Application Support/Cloud9Music/.
"""
import multiprocessing

# Track analysis runs in worker processes; in the bundled app those start this same program,
# so this must come before anything else.
if __name__ == "__main__":
    multiprocessing.freeze_support()

import os  # noqa: E402
import sys  # noqa: E402
import threading  # noqa: E402
from pathlib import Path  # noqa: E402

FROZEN = getattr(sys, "frozen", False)
RES = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
DATA = Path.home() / "Library" / "Application Support" / "Cloud9Music"
_OLD_DATA = DATA.parent / "Music Downloader"           # name used before the app was renamed
if _OLD_DATA.is_dir() and not DATA.exists():
    _OLD_DATA.rename(DATA)
DATA.mkdir(parents=True, exist_ok=True)

# Errors go to a log a bug report can include (the app has no console). Starts fresh past 2 MB.
LOG = DATA / "app.log"
import crashes  # noqa: E402
if __name__ == "__main__" and LOG.exists() and LOG.stat().st_size > 2_000_000 and not crashes.pending(DATA):
    LOG.unlink()
# Control characters (terminal escapes, stray carriage returns) are written as \xNN, never as themselves.
_CONTROL = {c: f"\\x{c:02x}" for c in [*range(32), 127] if c not in (9, 10)}


class _Stamped:
    """Starts every log entry with its UTC time, so it can be placed on a timeline. Further lines of the same entry
    (a traceback, or a song title with a line break in it) start with "  | ", so text can't pass itself off as a
    separate entry (log injection, ASVS V16.4.1)."""
    def __init__(self, f):
        self.f, self.at_start = f, True

    def write(self, s: str) -> int:
        for i, part in enumerate(s.splitlines(keepends=True)):
            if self.at_start:
                self.f.write("  | " if i else time.strftime("%Y-%m-%dT%H:%M:%SZ ", time.gmtime()))
            nl = part.endswith("\n")
            self.f.write(part.rstrip("\n").translate(_CONTROL) + ("\n" if nl else ""))
            self.at_start = nl
        return len(s)

    def flush(self):
        self.f.flush()

    def isatty(self):
        return False

    def __getattr__(self, name):   # encoding, fileno, buffer…: the real file's
        return getattr(self.f, name)


import time  # noqa: E402
sys.stdout = sys.stderr = _Stamped(open(LOG, "a", buffering=1, encoding="utf-8", errors="replace"))
import logging  # noqa: E402
logging.getLogger("werkzeug").setLevel(logging.ERROR)  # not every request the page makes, just errors

# Never write .pyc files into the (signed) app bundle.
sys.dont_write_bytecode = True

# Tell app.py where the bundled tools and the writable data folder are.
if FROZEN:
    os.environ.setdefault("MD_BIN_DIR", str(RES / "bin"))
os.environ.setdefault("MD_DATA_DIR", str(DATA))
os.environ.setdefault("SETTINGS_FILE", str(DATA / "settings.json"))

# Use the newest yt-dlp: a downloaded update if there is one, else the bundled copy.
import updater  # noqa: E402

UPDATES = DATA / "yt-dlp"
UPDATES.mkdir(exist_ok=True)
updater.activate(UPDATES, RES / "pylib")

import webview  # noqa: E402
from werkzeug.serving import WSGIRequestHandler, make_server  # noqa: E402


class _Handler(WSGIRequestHandler):
    def version_string(self):
        return "Cloud9Music"   # the Server header: not the server's or Python's version

import macapp  # noqa: E402
import backup  # noqa: E402
if __name__ == "__main__":      # a restore that's waiting: before app.py opens the files
    backup.apply(Path(os.environ["MD_DATA_DIR"]), Path(os.environ["SETTINGS_FILE"]))
import app as server  # noqa: E402  (imports yt_dlp, so must come after activate())
from version import APP_VERSION  # noqa: E402


def _watch_drops(window) -> None:
    """Files dropped on the window: pass their full paths to the page (Stems and Cloud Catch use them in place)."""
    import json
    from webview.dom import DOMEventHandler

    def on_drop(e):
        files = (e.get("dataTransfer") or {}).get("files") or []
        paths = [f.get("pywebviewFullPath") for f in files if f.get("pywebviewFullPath")]
        if paths:
            window.evaluate_js(f"window.c9Dropped && window.c9Dropped({json.dumps(paths)})")

    try:
        window.dom.document.events.drop += DOMEventHandler(on_drop, False, False)
    except Exception:  # noqa: BLE001 - without it, dropped files are uploaded instead
        pass


BG = {"dark": "#0a0a0a", "light": "#f5f5f5"}   # the page's --bg in each theme


def _blend_titlebar(window, theme: str, follow: bool = False) -> None:
    """Let the Mac title bar show the app's own background instead of grey: see-through bar, no title text
    (the app shows its name and version itself), traffic lights drawn for the theme. `follow`: with Match System
    the window takes the Mac's own look, so the page can see it change."""
    import AppKit
    from PyObjCTools import AppHelper
    light = theme == "light"

    def apply():
        w = window.native
        if w is None:
            return
        w.setTitlebarAppearsTransparent_(True)
        w.setTitleVisibility_(AppKit.NSWindowTitleHidden)
        r, g, b = (int(BG[theme][i:i + 2], 16) / 255 for i in (1, 3, 5))
        color = AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(r, g, b, 1.0)
        w.setBackgroundColor_(color)
        # pywebview paints the title bar's own view grey (the system window colour): give it the app's colour
        bar = w.contentView().superview().subviews().lastObject()
        if bar.respondsToSelector_("setBackgroundColor:"):
            bar.setBackgroundColor_(color)
        w.setAppearance_(None if follow else AppKit.NSAppearance.appearanceNamed_(
            AppKit.NSAppearanceNameAqua if light else AppKit.NSAppearanceNameDarkAqua))
    AppHelper.callAfter(apply)


TEXT_SIZES = {"normal": 1.0, "large": 1.12, "larger": 1.25}


def _attach_page(window) -> None:
    """Put the page in the window before it loads. pywebview waits until after, and then VoiceOver never follows the
    keyboard inside the page."""
    from PyObjCTools import AppHelper
    from webview.platforms.cocoa import BrowserView

    def apply():
        i = BrowserView.instances.get(window.uid)
        if i and not i.webview.window():
            i.webview.setValue_forKey_(False, "drawsBackground")   # the window's own color shows until the page does
            i.window.setContentView_(i.webview)
            i.window.makeFirstResponder_(i.webview)
    AppHelper.callAfter(apply)


def _text_size(window, size: str) -> None:
    """Zoom the whole page like Safari's Cmd +, so text, layout and clicks on waveforms all scale together."""
    import WebKit
    from PyObjCTools import AppHelper

    def find(view):
        if view.isKindOfClass_(WebKit.WKWebView):
            return view
        for sub in view.subviews():
            if (hit := find(sub)) is not None:
                return hit
        return None

    def apply():
        w = window.native
        web = find(w.contentView()) if w is not None else None
        if web is not None and web.respondsToSelector_("setPageZoom:"):
            web.setPageZoom_(TEXT_SIZES.get(size, 1.0))
    AppHelper.callAfter(apply)


def main() -> None:
    crashes.start(DATA)
    srv = make_server("127.0.0.1", 0, server.app, threaded=True, request_handler=_Handler)
    port = srv.server_port
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    server.start_background(port)
    updater.update_in_background(UPDATES, server.YTDLP_VERSION)

    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True  # store / label links open in your browser
    title = f"Cloud9Music {APP_VERSION}"
    window = webview.create_window(title, f"http://127.0.0.1:{port}/", width=1280, height=880,
                                   min_size=(760, 560),
                                   background_color=BG[server.theme_setting()])
    window.events.shown += lambda: _attach_page(window)
    window.events.loaded += lambda: _watch_drops(window)
    window.events.shown += lambda: _blend_titlebar(window, server.theme_setting(), server.theme_choice() == "auto")
    window.events.shown += lambda: _text_size(window, server.load_settings().get("text_size", "normal"))

    def set_theme(theme: str) -> None:       # the page's light / dark switch calls this
        if theme in BG:
            _blend_titlebar(window, theme)
        elif theme == "auto":
            _blend_titlebar(window, server.theme_setting(), True)
    window.expose(set_theme)

    def menu_state(state: str) -> None:      # which menu items can be used now, and which are ticked
        macapp.set_state(state)

    def menu_keys() -> None:                 # someone changed a shortcut
        macapp.refresh_keys()

    def quit_app() -> None:                  # after choosing a backup to restore; still asks if work is running
        from PyObjCTools import AppHelper
        AppHelper.callAfter(macapp.AppKit.NSApp.terminate_, None)
    window.expose(menu_state, menu_keys, quit_app)

    def set_text_size(size: str) -> None:    # Settings › Text size calls this
        _text_size(window, size)
    window.expose(set_text_size)

    def shutdown() -> None:
        server.ANALYZER.shutdown()   # stop analysis worker processes
        server.GRIDS.shutdown()      # and the Analyze tab's
        os._exit(0)                  # stop downloads and quit
    window.events.shown += lambda: macapp.install(window, server, shutdown)
    from webview.platforms.cocoa import BrowserView
    macapp.catch_opened(BrowserView)
    webview.start()
    shutdown()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        crashes.record()
        raise
