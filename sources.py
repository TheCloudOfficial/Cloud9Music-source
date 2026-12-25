"""Find legitimate places to buy or download a track the app can't download directly
(DRM-protected, Go+-only, region-blocked...).

Uses the release data the label attached to the upload (label name, ISRC = the exact
recording's ID, UPC = the release barcode, album, release date, the label's own Buy link)
to find the same recording elsewhere. Only open public APIs are queried (iTunes, Deezer,
MusicBrainz); sites that block automated requests get precise search links instead.

Kinds, best first:
  verified - the exact recording, confirmed by ISRC/UPC (or by artist+title+length)
  buy/free - links the label or uploader posted (SoundCloud Buy button, description links)
  pool     - DJ record pools (subscription), searched by artist + title
  search   - store searches, pre-filled
  link     - other pages (original page, possible YouTube match)
"""
import threading
import time
import json
import re
import unicodedata
import urllib.parse
import urllib.request

# host suffix → (label, kind). kind: "buy" | "free" | "link"
KNOWN_HOSTS = {
    "beatport.com": ("Beatport", "buy"),
    "bandcamp.com": ("Bandcamp", "buy"),
    "traxsource.com": ("Traxsource", "buy"),
    "junodownload.com": ("Juno Download", "buy"),
    "music.apple.com": ("Apple Music / iTunes", "buy"),
    "itunes.apple.com": ("iTunes Store", "buy"),
    "geo.music.apple.com": ("Apple Music / iTunes", "buy"),
    "amazon.com": ("Amazon Music", "buy"),
    "amazon.co.uk": ("Amazon Music", "buy"),
    "amazon.de": ("Amazon Music", "buy"),
    "qobuz.com": ("Qobuz", "buy"),
    "7digital.com": ("7digital", "buy"),
    "hypeddit.com": ("Hypeddit (free download)", "free"),
    "toneden.io": ("ToneDen (free download)", "free"),
    "lnk.to": ("Artist's official link page", "link"),
    "ffm.to": ("Artist's official link page", "link"),
    "smarturl.it": ("Artist's official link page", "link"),
    "found.ee": ("Artist's official link page", "link"),
    "linktr.ee": ("Artist's link page", "link"),
    "song.link": ("Artist's official link page", "link"),
    "album.link": ("Artist's official link page", "link"),
    "odesli.co": ("Artist's official link page", "link"),
    "orcd.co": ("Artist's official link page", "link"),
    "push.fm": ("Artist's official link page", "link"),
    "fanlink.to": ("Artist's official link page", "link"),
    "ditto.fm": ("Artist's official link page", "link"),
    "bfan.link": ("Artist's official link page", "link"),
    "distrokid.com": ("Artist's official link page", "link"),
}

STORE_SEARCHES = [
    ("Bandcamp", "https://bandcamp.com/search?q={q}&item_type=t"),
    ("Beatport", "https://www.beatport.com/search?q={q}"),
    ("Qobuz (lossless)", "https://www.qobuz.com/us-en/search?q={q}"),
    ("Amazon Music", "https://www.amazon.com/s?k={q}&i=digital-music"),
    ("Traxsource", "https://www.traxsource.com/search?term={q}"),
    ("Juno Download", "https://www.junodownload.com/search/?q%5Ball%5D%5B%5D={q}"),
    ("7digital", "https://us.7digital.com/search?q={q}"),
]

NOISE = re.compile(
    r"\s*[\(\[][^\)\]]*\b(official|video|audio|lyrics?|visuali[sz]er|free\s*d(own)?l(oad)?|download|out\s*now|"
    r"premiere|hd|hq|4k|m/?v|clip|explicit|clean|re-?master(ed)?|mastered)\b[^\)\]]*[\)\]]",
    re.I,
)
URL_RE = re.compile(r"https?://[^\s<>\"'\)\]]+")


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def clean_title(title: str) -> str:
    title = NOISE.sub("", title or "")
    title = re.split(r"\s+[|｜]\s+", title)[0]  # "Song | Genre | Channel" → "Song"
    return re.sub(r"\s{2,}", " ", title).strip(" -–")


def guess_artist_title(info: dict) -> tuple[str, str]:
    title = clean_title(info.get("track") or info.get("title") or "")
    artists = info.get("artists") or ([info["artist"]] if info.get("artist") else [])
    if artists:
        artist = artists[0]
        if title.lower().startswith(artist.lower() + " - "):
            title = title[len(artist) + 3:]
        return artist, title
    for sep in (" - ", " – ", " — "):
        if sep in title:
            a, b = title.split(sep, 1)
            return a.strip(), b.strip()
    uploader = re.sub(r"\s*(- Topic|VEVO|Official)$", "", info.get("uploader") or "", flags=re.I).strip()
    return uploader, title


def links_from_description(desc: str) -> list[dict]:
    out, seen = [], set()
    for url in URL_RE.findall(desc or ""):
        url = url.rstrip(".,;:!")
        host = urllib.parse.urlparse(url).hostname or ""
        host = host.removeprefix("www.")
        for suffix, (label, kind) in KNOWN_HOSTS.items():
            if host == suffix or host.endswith("." + suffix):
                if url not in seen:
                    seen.add(url)
                    out.append({"label": label, "url": url, "kind": kind,
                                "note": "Posted by the uploader"})
                break
    return out


def itunes_lookup(artist: str, title: str, timeout: float = 8) -> list[dict]:
    """Search the iTunes Store and keep only results whose title and artist really match."""
    # Search without bracketed version tags; they often differ between platforms.
    term = f"{artist} {re.sub(r'\s*[\(\[].*?[\)\]]', '', title)}".strip()
    if not term:
        return []
    url = "https://itunes.apple.com/search?" + urllib.parse.urlencode(
        {"term": term, "media": "music", "entity": "song", "limit": 10, "country": "US"})
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Cloud9Music/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            results = json.load(r).get("results", [])
    except Exception:  # noqa: BLE001 - lookup is best-effort
        return []
    want_title = _norm(re.sub(r"\s*[\(\[].*?[\)\]]", "", title))
    want_artist = _norm(artist)
    matches = []
    for res in results:
        name = _norm(res.get("trackName"))
        who = _norm(res.get("artistName"))
        if want_title and want_title in name and (not want_artist or want_artist in who or who in want_artist):
            price = res.get("trackPrice")
            matches.append({
                "label": "iTunes Store",
                "url": res.get("trackViewUrl"),
                "kind": "buy",
                "note": f"{res.get('artistName')} – {res.get('trackName')}"
                        + (f" · {res.get('collectionName')}" if res.get("collectionName") else "")
                        + (f" · ${price:.2f}" if isinstance(price, (int, float)) and price > 0 else ""),
            })
        if len(matches) >= 2:
            break
    return matches


UA = {"User-Agent": "Cloud9Music/1.0 (personal local app)"}


def _get_json(url: str, timeout: float = 8):
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except Exception:  # noqa: BLE001 - every lookup is best-effort
        return None


def label_from_lines(*lines: str) -> str | None:
    """'℗ 2014 Republic Records, a division of UMG Recordings, Inc.' → 'Republic Records'."""
    for line in lines:
        if not line:
            continue
        txt = re.sub(r"^[\s℗©(PpCc)]*\d{4}\s*", "", line).strip()
        txt = re.split(r",\s*(a division|under exclusive licen[cs]e|distributed)", txt, flags=re.I)[0]
        txt = re.split(r"\s+(under exclusive licen[cs]e)", txt, flags=re.I)[0].strip(" ,.")
        if txt:
            return txt
    return None


def deezer_by_isrc(isrc: str) -> dict | None:
    d = _get_json(f"https://api.deezer.com/track/isrc:{urllib.parse.quote(isrc)}")
    if not d or d.get("error") or not d.get("id"):
        return None
    album = _get_json(f"https://api.deezer.com/album/{urllib.parse.quote(str(d['album']['id']), safe='')}") or {} \
        if d.get("album") else {}
    return {"title": d.get("title"), "artist": (d.get("artist") or {}).get("name"), "duration": d.get("duration"),
            "link": d.get("link"), "album": (d.get("album") or {}).get("title"), "label": album.get("label"),
            "upc": album.get("upc"), "release_date": album.get("release_date")}


def itunes_by_upc(upc: str, title: str) -> list[dict]:
    """Same release (barcode) in the iTunes Store → the exact track, plus the full release."""
    d = _get_json("https://itunes.apple.com/lookup?" + urllib.parse.urlencode(
        {"upc": upc, "entity": "song", "country": "US"}))
    out, want = [], _norm(re.sub(r"\s*[\(\[].*?[\)\]]", "", title))
    for r in (d or {}).get("results", []):
        price = r.get("trackPrice") if r.get("wrapperType") == "track" else r.get("collectionPrice")
        price_txt = f" · ${price:.2f}" if isinstance(price, (int, float)) and price > 0 else ""
        if r.get("wrapperType") == "track" and want and want in _norm(r.get("trackName")):
            out.insert(0, {"label": "iTunes Store", "url": r.get("trackViewUrl"), "kind": "verified",
                           "note": f"Exact release (UPC match): {r.get('artistName')} – {r.get('trackName')}{price_txt}"})
        elif r.get("wrapperType") == "collection":
            out.append({"label": "iTunes Store (full release)", "url": r.get("collectionViewUrl"), "kind": "verified",
                        "note": f"{r.get('collectionName')}{price_txt}"})
    return out[:2]


_mb_lock = threading.Lock()
_mb_last = [0.0]


def _mb_get(path: str):
    """MusicBrainz allows 1 request per second."""
    with _mb_lock:
        wait = 1.1 - (time.time() - _mb_last[0])
        if wait > 0:
            time.sleep(wait)
        _mb_last[0] = time.time()
    return _get_json("https://musicbrainz.org/ws/2/" + path)


def musicbrainz_by_isrc(isrc: str) -> str | None:
    """Link to the recording in MusicBrainz (lists every release that carries it)."""
    d = _mb_get(f"isrc/{urllib.parse.quote(isrc)}?fmt=json")
    recs = (d or {}).get("recordings") or []
    return f"https://musicbrainz.org/recording/{recs[0]['id']}" if recs else None


def musicbrainz_by_upc(upc: str) -> dict | None:
    """Label + catalog number of this exact release, matched by its barcode."""
    short = upc.lstrip("0")
    variants = {upc, short, short.zfill(12), short.zfill(13)}
    q = " OR ".join(f"barcode:{v}" for v in variants if v)
    d = _mb_get(f"release?query={urllib.parse.quote(q)}&fmt=json&limit=3")
    for rel in (d or {}).get("releases") or []:
        if (rel.get("barcode") or "").lstrip("0") != short:
            continue
        info = (rel.get("label-info") or [{}])[0]
        return {"label": (info.get("label") or {}).get("name"), "catalog": info.get("catalog-number"),
                "release": rel.get("title"), "url": f"https://musicbrainz.org/release/{rel['id']}"}
    return None


RECORD_POOLS = [
    ("DJcity", "https://www.djcity.com/search?q={q}"),
    ("BPM Supreme", "https://app.bpmsupreme.com/d/search?q={q}&library=main"),
]


def release_facts(info: dict, release: dict | None) -> dict:
    """Everything known about the official release, merged from SoundCloud + public databases."""
    release = release or {}
    pm = release.get("publisher_metadata") or {}
    facts = {
        "label": release.get("label_name") or label_from_lines(pm.get("p_line"), pm.get("c_line")),
        "isrc": (pm.get("isrc") or "").strip().upper() or None,
        "upc": (pm.get("upc_or_ean") or "").strip() or None,
        "album": pm.get("album_title") or pm.get("release_title"),
        "year": (release.get("release_date") or "")[:4] or None,
        "catalog": None,
        "buy_url": release.get("purchase_url"),
        "buy_title": release.get("purchase_title"),
    }
    return facts


def find_sources(info: dict, release: dict | None = None) -> dict:
    """info: yt-dlp metadata. release: raw SoundCloud track data (label, ISRC, UPC...) when available."""
    artist, title = guess_artist_title(info)
    if (release or {}).get("publisher_metadata", {}).get("artist"):
        artist = release["publisher_metadata"]["artist"]
    query = f"{artist} {re.sub(r'\s*[\(\[].*?[\)\]]', '', title)}".strip() or (info.get("title") or "")
    q = urllib.parse.quote_plus(query)
    facts = release_facts(info, release)
    sources: list[dict] = []

    # 1) Exact recording via ISRC / UPC
    if facts["upc"]:
        sources += itunes_by_upc(facts["upc"], title)
    if facts["isrc"]:
        dz = deezer_by_isrc(facts["isrc"])
        if dz:
            facts["label"] = facts["label"] or dz.get("label")
            facts["album"] = facts["album"] or dz.get("album")
            sources.append({"label": "Deezer", "url": dz["link"], "kind": "verified",
                            "note": f"Exact recording (ISRC match) · label: {dz.get('label') or '?'} · stream only"})
        mb_rec = musicbrainz_by_isrc(facts["isrc"])
        if mb_rec:
            sources.append({"label": "MusicBrainz", "url": mb_rec, "kind": "verified",
                            "note": "Recording database: every release of this recording, with labels"})
    if facts["upc"]:
        mb_rel = musicbrainz_by_upc(facts["upc"])
        if mb_rel:
            facts["catalog"] = mb_rel.get("catalog")
            facts["label"] = facts["label"] or mb_rel.get("label")
    if not any(x["label"].startswith("iTunes") for x in sources):
        for m in itunes_lookup(artist, title):
            sources.append(m | {"kind": "verified", "note": "Matched by artist + title: " + m["note"]})

    # 2) Links from the label / uploader
    if facts["buy_url"] and URL_RE.match(facts["buy_url"]):
        sources.append({"label": facts["buy_title"] or "Label's Buy link", "url": facts["buy_url"], "kind": "buy",
                        "note": "The Buy button the label set on SoundCloud"})
    sources += [x for x in links_from_description(info.get("description")) if x["url"] != facts["buy_url"]]

    # 3) DJ record pools (subscription; they carry major-label releases, often with clean/intro edits)
    sources += [{"label": name, "url": tpl.format(q=q), "kind": "pool", "note": "Record pool · subscription"}
                for name, tpl in RECORD_POOLS]

    # 4) Store searches, plus the label's catalogue on Beatport
    if not any(x["label"].startswith(("iTunes", "Apple")) for x in sources):
        sources.append({"label": "Apple Music / iTunes", "url": f"https://music.apple.com/us/search?term={q}",
                        "kind": "search", "note": "Search"})
    sources += [{"label": name, "url": tpl.format(q=q), "kind": "search", "note": "Search"}
                for name, tpl in STORE_SEARCHES]
    if facts["label"]:
        lq = urllib.parse.quote_plus(facts["label"].split("/")[0].strip())
        sources.append({"label": f"Beatport: {facts['label'].split('/')[0].strip()} label page", "kind": "search",
                        "url": f"https://www.beatport.com/search/labels?q={lq}", "note": "Search"})

    page = info.get("webpage_url")
    if page:
        sources.append({"label": "Original page", "url": page, "kind": "link",
                        "note": "SoundCloud often shows a Buy link under the track"})
    return {"artist": artist, "title": title, "query": query, "facts": facts, "sources": sources}
