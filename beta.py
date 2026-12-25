"""Sending bug reports, crash reports, feedback and genre ratings to Cloud9Music. Nothing is sent by itself.

Talks to one small online service (the Cloudflare Worker in beta-service/):
- POST /report {kind, version, macos, body}: emailed to the team and kept.
"""
from __future__ import annotations

import os
import platform
import re
import ssl
from pathlib import Path

import requests
import requests.adapters

SERVICE = os.environ.get("C9_SERVICE", "https://api.cloud9musicbeta.com")   # beta-service/worker.js; "" hides reports + rating test
TIMEOUT = 15


class _TLS13(requests.adapters.HTTPAdapter):
    """Connects with TLS 1.3 or not at all: its cipher suites are all recommended ones (AEAD, forward secrecy)."""
    def init_poolmanager(self, *args, **kwargs):
        ctx = ssl.create_default_context()
        ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        super().init_poolmanager(*args, ssl_context=ctx, **kwargs)


_session = requests.Session()
_session.mount("https://", _TLS13())


def _post(path: str, body: dict) -> dict:
    r = _session.post(SERVICE + path, json=body, timeout=TIMEOUT, allow_redirects=False)
    try:
        out = r.json()
    except ValueError:
        out = {}
    if r.status_code >= 400 or not out.get("ok"):
        raise ValueError(out.get("error") or f"The Cloud9Music service answered {r.status_code}.")
    return out


def send(kind: str, body: dict, version: str) -> None:
    """kind: bug | feedback | ratings. Raises ValueError with a message for the user."""
    payload = {"kind": kind, "version": version, "macos": platform.mac_ver()[0], "body": body}
    try:
        _post("/report", payload)
    except requests.RequestException:
        raise ValueError("Couldn't reach Cloud9Music to send it. Check your internet connection and try again.")


_FRAME = re.compile(r'^(.*)File "(?:[^"]*/)?([^"/]*)", (line \d+.*)$')
_PRIVATE = [(re.compile(p, re.I), to) for p, to in (
    (r"\bhttps?://([^\s/?#'\"]+)[^\s'\"]*", r"\1/…"),                    # a link: only its site
    (r"(\[[\w:.+-]+\]) [^\s:]+(?=:)", r"\1 …"),                          # "[soundcloud] artist/song:" is a link too
    (r"""(?<!\w)["'“‘](?:.*["'”’](?!\w)|.*)""", "“…”"),                 # first quote to the last one, or to the end
    (r"~?/[^:]*/([^/:]+\.py:\d+)", r"\1"),                                 # a warning's place in the code
    (r"(?<![\w.])~?/(?:Users|Volumes|private|var|tmp|Library|Applications)/.*", "/…"),     # names have spaces: to the end
    (r"[^:]*\.(?:mp3|m4a|aac|mp4|flac|wav|aiff?|ogg|opus|webm|mov|mkv|m3u8?|part)\b", " …"))]


def log_tail(data_dir: Path, lines: int = 200) -> str:
    """The end of app.log for a bug report: what failed and where in the code, without links, file and folder names
    or anything in quotes (song names, drives, the Mac's username). Rather too much taken out than too little."""
    try:
        return clean((data_dir / "app.log").read_text(errors="replace").splitlines()[-lines:])
    except OSError:
        return ""


def clean(text: list[str]) -> str:
    out, code = [], False
    for line in text:
        if len(line) > 2000:
            line = line[:20] + " (long line left out)"              # the time only
        frame = _FRAME.match(line)
        if frame:
            line = "{}File {}, {}".format(*frame.groups())
        elif not (code and line.startswith("  |     ")):      # the app's own code, quoted under its File line, stays
            for find, to in _PRIVATE:
                line = find.sub(to, line)
        code = bool(frame)
        out.append(line)
    return "\n".join(out)
