"""Spotify and Apple Music links in the Downloader.

Neither service lets anyone download its audio (it's encrypted), so the app never tries. It reads the
link's public page for the song list (title, artist, length), and the Downloader then finds each song on
YouTube (official uploads, same length) and downloads that. Songs it can't find get a "Where to get it" list.

Only public pages are read, so private playlists and your own library can't be opened. Spotify's public
page lists the first 100 songs of a playlist.
"""
from __future__ import annotations

import html
import json
import re
import urllib.request

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) "
      "Version/18.0 Safari/605.1.15")
SPOTIFY = re.compile(r"^https?://open\.spotify\.com/(?:intl-[a-z-]+/)?(track|album|playlist)/([A-Za-z0-9]+)", re.I)
APPLE = re.compile(r"^https?://(?:geo\.)?music\.apple\.com/([a-z]{2})/(album|playlist|song)/", re.I)
SPOTIFY_CAP = 100


def is_stream_link(url: str) -> bool:
    return bool(SPOTIFY.match(url or "") or APPLE.match(url or ""))


def service(url: str) -> str:
    return "Spotify" if SPOTIFY.match(url or "") else "Apple Music"


def _get(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8", "ignore")


def _private(msg: str) -> RuntimeError:
    return RuntimeError(msg + " Only public playlists, albums and songs can be read; make the playlist public "
                        "(Spotify: ··· → Add to profile) or paste a public one.")


def read_spotify(url: str) -> dict:
    m = SPOTIFY.match(url)
    kind, sid = m.group(1).lower(), m.group(2)
    page = _get(f"https://open.spotify.com/embed/{kind}/{sid}")
    nd = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', page, re.S)
    if not nd:
        raise _private("Spotify didn't show this link's songs.")
    ent = ((((json.loads(nd.group(1)).get("props") or {}).get("pageProps") or {}).get("state") or {})
           .get("data") or {}).get("entity") or {}
    if not ent:
        raise _private("Spotify didn't show this link's songs (it may be private or removed).")
    tracks = []
    if kind == "track":
        artists = ", ".join(a.get("name", "") for a in ent.get("artists") or []) or ent.get("subtitle") or ""
        tracks.append({"title": ent.get("name") or ent.get("title") or "", "artist": artists,
                       "duration": (ent.get("duration") or 0) / 1000 or None,
                       "page_url": f"https://open.spotify.com/track/{sid}"})
    else:
        for t in ent.get("trackList") or []:
            uri = t.get("uri") or ""
            tracks.append({"title": t.get("title") or "", "artist": (t.get("subtitle") or "").replace("\xa0", " "),
                           "duration": (t.get("duration") or 0) / 1000 or None,
                           "page_url": ("https://open.spotify.com/track/" + uri.split(":")[-1]) if uri else url})
    tracks = [t for t in tracks if t["title"]]
    title = ent.get("name") or ent.get("title") or "Spotify"
    note = None
    if kind != "track" and len(tracks) >= SPOTIFY_CAP:
        note = (f"Spotify's public page lists only the first {SPOTIFY_CAP} songs, so only those are downloaded. "
                "For longer playlists, split them into playlists of 100 or fewer.")
    return {"service": "Spotify", "kind": kind, "title": title, "tracks": tracks, "note": note}


def read_apple(url: str) -> dict:
    m = APPLE.match(url)
    kind = m.group(2).lower()
    page = _get(url)
    sd = re.search(r'<script type="application/json" id="serialized-server-data">(.*?)</script>', page, re.S)
    if not sd:
        raise _private("Apple Music didn't show this link's songs.")
    data = json.loads(sd.group(1))
    tracks, seen = [], set()

    def walk(o):
        if isinstance(o, dict):
            if str(o.get("id", "")).startswith(("track-lockup", "song-lockup")) and o.get("title") and o.get("artistName"):
                sid = str(o["id"]).rsplit(" - ", 1)[-1]
                if sid not in seen:
                    seen.add(sid)
                    tracks.append({"title": o["title"], "artist": o["artistName"],
                                   "duration": (o.get("duration") or 0) / 1000 or None, "apple_id": sid})
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(data)
    pick = re.search(r"[?&]i=(\d+)", url)
    if kind == "song" or pick:
        want = pick.group(1) if pick else url.rstrip("/").rsplit("/", 1)[-1]
        one = [t for t in tracks if t["apple_id"] == want]
        if one:
            tracks = one
        elif kind == "song":
            og = re.search(r'<meta property="og:title" content="([^"]+)"', page)
            name = html.unescape(og.group(1)) if og else ""
            tracks = tracks[:1] if tracks else []
            if not tracks and " by " in name:
                t, a = name.rsplit(" by ", 1)
                tracks = [{"title": t.strip(), "artist": a.split(" on Apple")[0].strip(), "duration": None}]
    cc = m.group(1)
    for t in tracks:
        if t.get("apple_id"):
            t["page_url"] = f"https://music.apple.com/{cc}/song/{t['apple_id']}"
    og = re.search(r'<meta property="og:title" content="([^"]+)"', page)
    title = re.sub(r"\s+on\s+Apple\s+Music.*$", "", html.unescape(og.group(1)).replace("\u200e", "")).strip() \
        if og else "Apple Music"
    if not tracks:
        raise _private("Apple Music didn't show any songs for this link.")
    return {"service": "Apple Music", "kind": kind, "title": title, "tracks": tracks, "note": None}


def read(url: str) -> dict:
    return read_spotify(url) if SPOTIFY.match(url) else read_apple(url)
