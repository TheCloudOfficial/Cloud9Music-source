"""Builds a DJ set from your downloads + your rekordbox library.

1. Understand the request: set type (preset or free text like "rooftop sunset, melodic house"),
   length + a 10-20 minute buffer, genres, optional BPM range.
2. Seeds = your downloads that fit the genres. They set the "vibe": BPM, keys, genres.
3. Library tracks are scored for how well they match that vibe:
   genre, BPM, harmonic key, energy, and your own playlists. Tracks that share playlists with
   the seeds, or sit in playlists named like the set ("sunset", "peak", "tech house"), score higher.
4. Sequencing: walks the set from start to finish, following an energy/BPM curve for the set
   type, preferring harmonic key moves (Camelot ±1 / relative) and small BPM steps, until the
   length reaches the target + buffer.

Length counts the part of each song you actually play, not the whole file: DJs often play only half or a
quarter of a song, sometimes all of it. "How much of each song" picks that share; Auto assumes a mix of the
three (about half on average), a bit less of long extended mixes and of hip hop / open format, more of short
edits and of lounge sets.
"""
import random
import re
import unicodedata
import statistics

from analysis import display_genre, genre_family, genre_sim, key_compat, norm_genre, to_camelot

PRESETS = {
    "warmup":  {"label": "Warm-up / opening", "energy": (3.5, 6.0), "bpm": (0.0, 0.55), "shape": "linear",
                "words": ["warm", "opening", "opener", "early", "doors"]},
    "peak":    {"label": "Peak time", "energy": (7.0, 9.0), "bpm": (0.45, 1.0), "shape": "rise",
                "words": ["peak", "prime", "banger", "main room", "mainroom", "headline", "hype", "club", "rave"]},
    "closing": {"label": "Closing", "energy": (8.0, 5.0), "bpm": (0.8, 0.35), "shape": "linear",
                "words": ["closing", "close", "last", "end of night", "outro"]},
    "sunset":  {"label": "Sunset / melodic", "energy": (4.5, 6.5), "bpm": (0.2, 0.6), "shape": "linear",
                "words": ["sunset", "melodic", "rooftop", "day party", "daytime", "pool", "beach", "boat"]},
    "open":    {"label": "Open format / party", "energy": (5.5, 8.5), "bpm": (0.2, 0.9), "shape": "rise",
                "words": ["open format", "party", "wedding", "birthday", "bar", "mixed", "throwback", "crowd"]},
    "lounge":  {"label": "Lounge / dinner / cocktail", "energy": (2.5, 4.5), "bpm": (0.0, 0.4), "shape": "linear",
                "words": ["lounge", "dinner", "cocktail", "restaurant", "brunch", "chill", "background", "lobby"]},
    "afters":  {"label": "Afters / deep", "energy": (5.0, 7.0), "bpm": (0.3, 0.7), "shape": "linear",
                "words": ["after", "afters", "deep", "late night", "underground", "minimal"]},
}
GENRE_BPM = {
    "tech house": (124, 130), "house": (120, 128), "deep house": (118, 124), "afro house": (118, 124),
    "melodic house": (118, 124), "progressive house": (122, 128), "bass house": (124, 130),
    "techno": (128, 140), "melodic techno": (120, 128), "hard techno": (140, 155), "trance": (130, 140),
    "hip hop": (85, 105), "trap": (130, 150), "r&b": (80, 100), "reggaeton": (88, 100), "afrobeats": (100, 115),
    "amapiano": (110, 116), "drum & bass": (170, 176), "dubstep": (138, 150), "pop": (95, 128),
    "dance": (120, 128), "electro house": (126, 130), "uk garage": (128, 136), "jersey club": (135, 145),
    "disco": (110, 124), "nu disco": (112, 124), "disco house": (120, 126),
}
# How much of each song is played: a fixed share, or "auto" (a mix of whole songs, halves and quarters).
PLAY_SHARES = {"full": 1.0, "most": 0.75, "half": 0.5, "quarter": 0.25}
AUTO_SHARE = 0.25 * 1.0 + 0.40 * 0.5 + 0.35 * 0.25      # some whole, most about half, some a quarter ≈ 0.54
MIN_PLAY = 45                                           # nobody plays less than ~45 s of a song


def play_time(t: dict, spec: dict) -> float:
    """Seconds of this song you're expected to play in the set."""
    d = float(t.get("duration") or 0)
    if d <= 0:
        return 0.0
    style = spec.get("play") or "auto"
    if style in PLAY_SHARES:
        share = PLAY_SHARES[style]
    elif spec.get("preset") == "lounge":
        share = 0.9                                     # background sets let songs run
    else:
        share = AUTO_SHARE
        if genre_family(t.get("genre")) in ("hip hop", "pop") or spec.get("preset") == "open":
            share *= 0.85                               # quicker mixing
        if d >= 6 * 60:
            share *= 0.85                               # extended mixes: long intros and outros get skipped
        elif d <= 3 * 60:
            share = min(1.0, share * 1.25)              # short edits are mostly played through
    return round(min(d, max(MIN_PLAY, d * share)), 1)


FAMILY_BPM = {"house": (120, 128), "techno": (128, 140), "hip hop": (85, 105), "bass": (140, 175), "pop": (95, 128)}


# ------------------------------------------------------------ request parsing
def parse_request(req: dict, known_genres: list[str]) -> dict:
    text = (req.get("description") or "").lower()
    preset = req.get("set_type") or ""
    if preset not in PRESETS:
        preset = next((k for k, p in PRESETS.items() if any(w in text for w in p["words"])), "peak")
    exclude = [display_genre(g) for g in (req.get("exclude_genres") or []) if norm_genre(g)]
    genres = [g for g in (req.get("genres") or []) if norm_genre(g) and not _left_out(g, exclude)]
    if text:  # genres mentioned in the description
        for g in sorted(set(known_genres) | set(GENRE_BPM), key=len, reverse=True):
            ng = norm_genre(g)
            if ng and re.search(rf"\b{re.escape(ng)}\b", text) and not any(genre_sim(ng, x) == 1 for x in genres) \
                    and not _left_out(ng, exclude):
                genres.append(display_genre(ng))
    minutes = max(5, int(req.get("minutes") or 60))
    buffer = min(20, max(10, int(req.get("buffer") or 15)))
    return {"preset": preset, "label": PRESETS[preset]["label"], "genres": genres, "minutes": minutes,
            "buffer": buffer, "target": (minutes + buffer) * 60,
            "play": req.get("play") if req.get("play") in PLAY_SHARES else "auto", "max": (minutes + 20) * 60,
            "min": (minutes + 10) * 60, "bpm_min": req.get("bpm_min"), "bpm_max": req.get("bpm_max"),
            "energy": energy_band(req), "exclude_genres": exclude,
            "strict_genres": bool(req.get("strict_genres")) and bool(genres), "text": text,
            "keys": _camelots(req.get("keys")), "exclude_keys": _camelots(req.get("exclude_keys"))}


def _camelots(keys) -> list[str]:
    return list(dict.fromkeys(c for c in (to_camelot(str(k)) for k in keys or []) if c))


def _key_ok(t: dict, spec: dict) -> bool:
    """The keys you picked. A song whose key isn't known stays out once you pick keys to use, but isn't left out
    by a key you only excluded."""
    k = t.get("camelot")
    return k not in spec["exclude_keys"] and (not spec["keys"] or k in spec["keys"])


def _left_out(genre: str | None, exclude: list[str]) -> bool:
    """A genre you chose to leave out. Exact match only: leaving out 'House' keeps 'Tech House'."""
    g = norm_genre(genre)
    return bool(g) and any(g == norm_genre(x) for x in exclude)


GENRE_LOOSE = 0.65    # default: picked genres plus close ones ('Melodic House' ~ 'Melodic Techno')


def _genre_fits(track: dict, genres: list[str], strict: bool) -> bool:
    """Strict ("Only the genres I picked"): the track's genre tag is exactly one you picked.
    Otherwise close genres count too."""
    if strict:
        g = norm_genre(track.get("genre"))
        return bool(g) and any(g == norm_genre(x) for x in genres)
    return _genre_ok(track, genres) >= GENRE_LOOSE


def energy_band(req: dict) -> tuple[float, float, float] | None:
    """Your energy choice: (lowest, highest, middle), e.g. middle 6 ± 2 → (4, 8, 6). None = follow the set type."""
    mid, rng = req.get("energy_mid"), req.get("energy_range")
    if mid is None or rng is None:
        return None
    m, r = min(10.0, max(1.0, float(mid))), min(4.5, max(0.5, float(rng)))
    return max(1.0, m - r), min(10.0, m + r), m


def _energy_ok(t: dict, band: tuple | None) -> bool:
    """Inside your energy range. Estimated energies (library tracks) get half a point of slack;
    a track with no energy at all isn't ruled out."""
    if not band or t.get("energy") is None:
        return True
    slack = 0.5 if t.get("energy_estimated") else 0.0
    return band[0] - slack <= t["energy"] <= band[1] + slack


def bpm_band(spec: dict, seeds: list[dict]) -> tuple[float, float]:
    if spec["bpm_min"] and spec["bpm_max"]:
        return float(spec["bpm_min"]), float(spec["bpm_max"])
    seed_bpms = sorted(s["bpm"] for s in seeds if s.get("bpm"))
    if len(seed_bpms) >= 3:
        lo = seed_bpms[int(len(seed_bpms) * 0.15)]
        hi = seed_bpms[min(len(seed_bpms) - 1, int(len(seed_bpms) * 0.85))]
        return lo - 2, hi + 2
    for g in spec["genres"]:
        ng = norm_genre(g)
        if ng in GENRE_BPM:
            return GENRE_BPM[ng]
        if genre_family(ng) in FAMILY_BPM:
            return FAMILY_BPM[genre_family(ng)]
    if seed_bpms:
        return min(seed_bpms) - 3, max(seed_bpms) + 3
    return (90, 130) if spec["preset"] == "open" else (120, 128)


# --------------------------------------------------------------- scoring
def _genre_ok(track: dict, genres: list[str]) -> float:
    if not genres:
        return 0.6
    return max((genre_sim(track.get("genre"), g) for g in genres), default=0.0)


def _bpm_in(bpm: float | None, lo: float, hi: float, slack: float = 3) -> bool:
    return bool(bpm) and lo - slack <= bpm <= hi + slack


def _match_key(artist: str, title: str) -> str:
    t = re.sub(r"\s*[\(\[].*?[\)\]]", "", title or "").lower()
    return re.sub(r"[^a-z0-9]+", "", (artist or "").lower().split(",")[0].split("&")[0]) + "|" + re.sub(r"[^a-z0-9]+", "", t)


def _song_key(t: dict) -> str:
    """Same recording (mix name included), however many times it's in the library."""
    return re.sub(r"[^a-z0-9]+", "", unicodedata.normalize("NFKD", f"{t.get('artist') or ''}|{t.get('title') or ''}")
                  .casefold()) or (t.get("path") or "")


def _file_of(t: dict) -> str:
    return t.get("found_path") or t.get("path") or ""


def estimate_energy(t: dict, lo: float, hi: float, playlist_names: list[str]) -> float:
    """Library tracks rarely have an energy value: estimate from BPM position + playlist names."""
    e = 5.0
    if t.get("bpm") and hi > lo:
        e += max(-1.5, min(1.5, ((t["bpm"] - (lo + hi) / 2) / ((hi - lo) / 2)) * 1.5))
    names = " ".join(playlist_names).lower()
    if re.search(r"peak|banger|hype|hard|rave|club|turn ?up", names):
        e += 1.2
    if re.search(r"chill|sunset|lounge|dinner|restaurant|cocktail|brunch|deep|warm|melodic", names):
        e -= 1.2
    return max(1.0, min(10.0, e))


def _origin(c: dict, download_dir: str | None) -> str:
    """"download" for your downloads, including a rekordbox entry whose file is in the downloads folder
    (a download you imported into rekordbox); otherwise "rekordbox"."""
    if c.get("source") == "download":
        return "download"
    if download_dir:
        for p in (c.get("found_path"), c.get("path")):
            if p and (p == download_dir or p.startswith(download_dir.rstrip("/") + "/")):
                return "download"
    return "rekordbox"


def build(req: dict, downloads: list[dict], library, seed: int | None = None,
          download_dir: str | None = None) -> dict:
    """library_share (0-100) is how much of the set comes from rekordbox: 0 = only your downloads,
    100 = only rekordbox (downloads still set the vibe, but none are used), in between = that share."""
    rng = random.Random(seed)
    share = max(0, min(100, int(req.get("library_share", 40)))) / 100
    lib_tracks = library.tracks if library else []
    known_genres = sorted({t["genre"] for t in lib_tracks + downloads if t.get("genre")})
    spec = parse_request(req, known_genres)
    excluded = set(req.get("exclude") or [])
    only_on_disk = bool(req.get("only_on_disk"))
    folder = bool(req.get("folder"))        # a set from one folder: all its songs in the best order

    # Seeds: analyzed downloads that fit the genres
    seeds = [dict(d, source="download", uid="d:" + d["path"], on_disk=True) for d in downloads
             if d.get("bpm") and d.get("duration") and ("d:" + d["path"]) not in excluded]
    strict = spec["strict_genres"]
    seeds = [s for s in seeds if not _left_out(s.get("genre"), spec["exclude_genres"]) and _key_ok(s, spec)]
    if spec["genres"]:
        seeds = [s for s in seeds if _genre_fits(s, spec["genres"], strict)]
    lo, hi = bpm_band(spec, seeds)
    if folder and seeds and not (spec["bpm_min"] and spec["bpm_max"]):
        lo, hi = min(s["bpm"] for s in seeds), max(s["bpm"] for s in seeds)    # every song in it, whatever its tempo
    seeds = [s for s in seeds if (_bpm_in(s["bpm"], lo, hi, 4) or _bpm_in(s["bpm"] * 2, lo, hi, 4)
             or _bpm_in(s["bpm"] / 2, lo, hi, 4)) and _energy_ok(s, spec["energy"])]

    # Playlist signals from your rekordbox library
    pl_of: dict[str, list[str]] = {}
    for p in (library.playlists if library else []):
        for tid in p["track_ids"]:
            pl_of.setdefault(tid, []).append(p["name"])
    seed_keys = {_match_key(s.get("artist"), s.get("title")) for s in seeds}
    seed_lib_ids = {t["id"] for t in lib_tracks if _match_key(t["artist"], t["title"]) in seed_keys}
    seed_playlists = {n for tid in seed_lib_ids for n in pl_of.get(tid, [])}
    words = PRESETS[spec["preset"]]["words"] + [norm_genre(g) for g in spec["genres"]]
    vibe_playlists = {p["name"] for p in (library.playlists if library else [])
                      if any(w and w in p["name"].lower() for w in words)}

    seed_bpm = statistics.median([s["bpm"] for s in seeds]) if seeds else (lo + hi) / 2
    seed_cams = [s["camelot"] for s in seeds if s.get("camelot")]
    seed_genres = list(dict.fromkeys(s["genre"] for s in seeds if s.get("genre"))) or spec["genres"]

    candidates = []
    for s in seeds:
        s["vibe"], s["why"] = 1.0, ["From your folder" if folder else "From your downloads"]
        candidates.append(s)
    if req.get("include_library", True) and (share > 0 or folder):     # a folder set still gets library ideas
        for t in lib_tracks:
            uid = "r:" + t["id"]
            if uid in excluded or t["id"] in seed_lib_ids or not t.get("bpm") or not t.get("duration"):
                continue
            if only_on_disk and not t.get("on_disk"):
                continue
            if not _bpm_in(t["bpm"], lo, hi) or not _key_ok(t, spec):
                continue
            names = pl_of.get(t["id"], [])
            shared = [n for n in names if n in seed_playlists]
            named = [n for n in names if n in vibe_playlists]
            g = _genre_ok(t, spec["genres"]) if spec["genres"] else max(
                (genre_sim(t.get("genre"), x) for x in seed_genres), default=0.4)
            if _left_out(t.get("genre"), spec["exclude_genres"]):
                continue
            # Picked genres: close genres and your set-named playlists ("Peak time") may add other styles,
            # unless you asked for only the genres you picked.
            if spec["genres"] and (not _genre_fits(t, spec["genres"], True) if strict else (g < GENRE_LOOSE and not named)):
                continue
            co = min(1.0, 0.5 * len(shared) + 0.35 * len(named))
            b = max(0.0, 1 - abs(t["bpm"] - seed_bpm) / 8)
            k = max((key_compat(t.get("camelot"), c) for c in seed_cams), default=0.5)
            vibe = 0.35 * g + 0.25 * co + 0.15 * b + 0.15 * k + 0.05 * min(1, t.get("playcount", 0) / 5) \
                + 0.05 * (1 if t.get("rating") else 0)
            why = []
            if shared:
                why.append(f"In your playlist “{shared[0]}” with tracks from this set")
            elif named:
                why.append(f"From your playlist “{named[0]}”")
            if g >= 1:
                why.append(f"Genre: {t.get('genre')}")
            elif g >= 0.65:
                why.append(f"Close genre: {t.get('genre')}")
            row = dict(t, uid=uid, vibe=round(vibe, 3), why=why)
            if row.get("energy") is None:
                row["energy"], row["energy_estimated"] = estimate_energy(t, lo, hi, names), True
            if not _energy_ok(row, spec["energy"]):
                continue
            candidates.append(row)
    # keep the best-matching library tracks; a song in the library more than once counts once
    # (the copy whose file is here wins)
    lib_c, seen = [], set()
    for c in sorted((c for c in candidates if c["source"] == "rekordbox"),
                    key=lambda c: (not c.get("on_disk"), -c["vibe"])):
        k = _song_key(c)
        if k not in seen:
            seen.add(k)
            lib_c.append(c)
    lib_c = sorted(lib_c, key=lambda c: -c["vibe"])[:400]
    pool = [c for c in candidates if c["source"] == "download"] + lib_c
    for c in pool:
        c["origin"] = _origin(c, download_dir)
        c["play"] = play_time(c, spec)
    # The ends of the slider are strict: only rekordbox, or only your downloads.
    ideas_only = []
    if folder:                          # the set is the folder; the library is for the ideas between its songs
        ideas_only = [c for c in pool if c["source"] != "download"]
        pool = [c for c in pool if c["source"] == "download"]
        share = 0.0
    elif share >= 1:
        pool = [c for c in pool if c["origin"] == "rekordbox"]
    elif share <= 0:
        pool = [c for c in pool if c["origin"] == "download"]

    # ------------------------------------------------------------ sequencing
    p = PRESETS[spec["preset"]]

    def curve(pos: float, a: float, b: float) -> float:
        if p["shape"] == "rise":
            return a + (b - a) * min(1.0, pos / 0.7)
        return a + (b - a) * pos

    def target_bpm(pos: float) -> float:
        lo_pos, hi_pos = p["bpm"]
        return lo + (hi - lo) * curve(pos, lo_pos, hi_pos)

    band = spec["energy"]

    def target_energy(pos: float) -> float:
        """The set type's energy shape. With your energy choice, the same shape is centered on your
        middle value and kept to the inner half of your range, so the set's median sits near it."""
        a, b = p["energy"]
        e = curve(pos, a, b)
        if not band:
            return e
        lo_e, hi_e, mid = band
        norm = (e - min(a, b)) / (abs(b - a) or 1)
        return mid + (norm - 0.5) * (hi_e - lo_e) / 2

    def fit(c: dict, cur: dict | None, pos: float, recent_artists: list[str]) -> float:
        e_t = target_energy(pos)
        e = c.get("energy") or 5.5
        # When you set the energy it matters more: a full point off your target costs about as much as
        # a key clash, so the set's median lands near your middle value.
        s = (0.20 * max(0, 1 - abs(e - e_t) / 4)) if not band else 0.55 * max(0, 1 - abs(e - e_t) / 2.5)
        s += 0.25 * max(0, 1 - abs(c["bpm"] - target_bpm(pos)) / 4)
        s += 0.20 * c["vibe"]
        if cur:
            s += 0.25 * key_compat(cur.get("camelot"), c.get("camelot"))
            jump = abs(c["bpm"] - cur["bpm"]) / cur["bpm"]
            s -= 1.5 * max(0, jump - 0.03)          # avoid big tempo jumps (>3%)
            going = target_bpm(min(1, pos + 0.1)) - target_bpm(pos)
            if going * (c["bpm"] - cur["bpm"]) < 0 and abs(c["bpm"] - cur["bpm"]) > 1:
                s -= 0.06                           # don't move against the set's tempo direction
        if (c.get("artist") or "").lower() in recent_artists:
            s -= 0.3
        if not c.get("on_disk"):
            s -= 0.12                               # prefer tracks whose file you actually have
        return s + rng.uniform(0, 0.04)

    def wanted_origin() -> str | None:
        """Keep the set at the share you asked for: whichever side is behind gets the next track."""
        if share <= 0 or share >= 1:
            return None
        behind = share * (len(order) + 1) - sum(1 for o in order if o["origin"] == "rekordbox")
        return "rekordbox" if behind >= 0.5 else "download" if behind <= -0.5 else None

    order, total, cur = [], 0.0, None
    remaining = list(pool)
    if folder:
        # Every song in the folder, slowest to fastest (fastest to slowest for a set that winds down). Among songs
        # within ~1.5 BPM of the next one, the one whose key mixes best with the last goes first, calmer before busier.
        rising = p["bpm"][1] >= p["bpm"][0]
        left = sorted(remaining, key=lambda c: c["bpm"], reverse=not rising)
        while left:
            nxt = left[0]["bpm"]
            near = [c for c in left if abs(c["bpm"] - nxt) <= max(1.5, nxt * 0.012)]
            best = max(near, key=lambda c: (key_compat(cur.get("camelot"), c.get("camelot")) if cur else 0,
                                            -(c.get("energy") or 5.5) if rising else (c.get("energy") or 5.5)))
            left.remove(best)
            order.append(dict(best, start=total, transition=transition_note(cur, best)))
            total += best["play"]
            cur = best
        remaining = []
        spec["min"] = spec["max"] = int(total)
    while remaining and total < spec["target"]:
        pos = total / spec["target"]
        recent = [(o.get("artist") or "").lower() for o in order[-3:]]
        want = wanted_origin()
        choices = [c for c in remaining if c["origin"] == want] if want else remaining
        best = max(choices or remaining, key=lambda c: fit(c, cur, pos, recent))
        if total + best["play"] > spec["max"] and total >= spec["min"]:
            break
        remaining.remove(best)
        used = (_song_key(best), _file_of(best))
        remaining = [c for c in remaining if _song_key(c) != used[0] and _file_of(c) != used[1]]
        order.append(dict(best, start=total, transition=transition_note(cur, best)))
        total += best["play"]
        cur = best

    seq = sequence(order)
    return {
        "spec": {k: spec[k] for k in ("preset", "label", "genres", "minutes", "buffer", "play")} | {
            "bpm_range": [round(lo), round(hi)], "target_min": spec["min"] // 60, "target_max": spec["max"] // 60,
            "energy": list(band) if band else None, "exclude_genres": spec["exclude_genres"],
            "strict_genres": spec["strict_genres"], "keys": spec["keys"], "exclude_keys": spec["exclude_keys"]},
        "tracks": seq["tracks"], "total": seq["total"],
        "stats": seq["stats"] | {"seeds": len(seeds), "candidates": len(pool)},
        "suggestions": suggest(order, [c for c in remaining + ideas_only if _energy_ok(c, band)]),
        "presets": {k: v["label"] for k, v in PRESETS.items()},
    }


# ------------------------------------------------------- order + transitions
def transition_note(cur: dict | None, nxt: dict) -> str | None:
    """'4A → 5A ✓ · +1 BPM' for the mix from one track into the next."""
    if not cur:
        return None
    kc = key_compat(cur.get("camelot"), nxt.get("camelot"))
    diff = nxt["bpm"] - cur["bpm"] if nxt.get("bpm") and cur.get("bpm") else 0      # a song you added may have none
    return (f"{cur.get('camelot') or '?'} → {nxt.get('camelot') or '?'}"
            + (" ✓" if kc >= 0.9 else " ~" if kc >= 0.5 else "")
            + (f" · {diff:+.0f} BPM" if abs(diff) >= 1 else ""))


def _played(t: dict) -> float:
    return t.get("play") or t.get("duration") or 0


def sequence(tracks: list[dict]) -> dict:
    """Start times, 'Mix in' notes and stats for tracks in this order (after you rearrange a set)."""
    out, total, prev = [], 0.0, None
    for t in tracks:
        out.append({k: v for k, v in t.items() if k != "comments"}
                   | {"start": total, "transition": transition_note(prev, t),
                      "harmonic": bool(prev) and key_compat(prev.get("camelot"), t.get("camelot")) >= 0.9})
        total += _played(t)
        prev = t
    harmonic = sum(1 for a, b in zip(out, out[1:]) if key_compat(a.get("camelot"), b.get("camelot")) >= 0.9)
    energies = [t["energy"] for t in out if t.get("energy") is not None]
    return {"tracks": out, "total": total,
            "stats": {"music": sum(t.get("duration") or 0 for t in out),"energy_median": round(statistics.median(energies), 1) if energies else None,
                      "energy_low": min(energies, default=None), "energy_high": max(energies, default=None),
                      "downloads": sum(1 for t in out if t.get("origin", t["source"]) == "download"),
                      "library": sum(1 for t in out if t.get("origin", t["source"]) == "rekordbox"),
                      "harmonic": harmonic, "transitions": max(0, len(out) - 1),
                      "missing": sum(1 for t in out if not t.get("on_disk"))}}


# ------------------------------------------------------- songs you add yourself
def hand_pick(t: dict, uid: str, spec: dict, playlist_names: list[str], download_dir: str | None = None) -> dict:
    """Any song of yours, in the shape a built set's tracks have."""
    row = dict(t, uid=uid, vibe=0.5, why=["You added this one"])
    if uid.startswith("d:"):
        row |= {"source": "download", "on_disk": True}
    elif row.get("energy") is None:
        lo, hi = spec.get("bpm_range") or (120, 128)
        row |= {"energy": estimate_energy(t, lo, hi, playlist_names), "energy_estimated": True}
    return row | {"origin": _origin(row, download_dir), "play": play_time(row, spec)}


def best_spot(order: list[dict], t: dict) -> int:
    """Where in the set t mixes best: closest keys, BPM and energy to the songs on both sides of it."""
    def mix(a: dict, b: dict) -> float:
        jump = abs(a["bpm"] - b["bpm"]) / a["bpm"] if a.get("bpm") and b.get("bpm") else 0.05
        return key_compat(a.get("camelot"), b.get("camelot")) - 12 * jump - abs(_energy(a) - _energy(b)) / 10

    def gain(i: int) -> float:              # what putting it here adds, less the mix it splits up
        a, b = order[i - 1] if i else None, order[i] if i < len(order) else None
        if a and b:
            return (mix(a, t) + mix(t, b)) / 2 - mix(a, b) / 4
        return mix(a or t, t if a else b) * 0.75 if a or b else 0.0
    return max(range(len(order) + 1), key=gain)


# ------------------------------------------------------- ideas between tracks
IDEA_EVERY = 3             # look at a spot after every 3rd track
IDEA_BUDGET = 20 * 60      # enough ideas for about 20 extra minutes (one pick per spot)


def _energy(t: dict) -> float:
    return t.get("energy") or 5.5


def _short(t: dict) -> str:
    title = re.sub(r"\s*[\(\[].*?[\)\]]", "", t.get("title") or "").strip() or (t.get("title") or "this track")
    return title if len(title) <= 40 else title[:38].rstrip() + "…"


def _idea_for(a: dict, b: dict | None, recent: list[dict], kind: str, pool: list[dict], taken: set) -> dict | None:
    """The best lift ('up') or breather ('down') to play between a and b, with the reasons."""
    level = statistics.mean(_energy(t) for t in recent)
    best = None
    for min_key in (0.9, 0.5, 0.0):                 # a harmonic mix first; a close key or a clash only if nothing else fits
        best_s = None
        for c in pool:
            if not c.get("bpm") or not c.get("duration") or _song_key(c) in taken or _file_of(c) in taken:
                continue
            d = (_energy(c) - level) if kind == "up" else (level - _energy(c))
            if d < 1:                               # must clearly change the energy
                continue
            jump = abs(c["bpm"] - a["bpm"]) / a["bpm"]
            if jump > 0.06:                         # too big a tempo change to mix in
                continue
            ka = key_compat(a.get("camelot"), c.get("camelot"))
            if ka < min_key:
                continue
            kb = key_compat(c.get("camelot"), b.get("camelot")) if b else 0.5
            s = (0.25 * min(1, d / 2.5) + 0.3 * ka + 0.15 * kb + 0.2 * max(0, 1 - jump / 0.04)
                 + 0.15 * (c.get("vibe") or 0) + (0.05 if c.get("on_disk") else -0.12))
            if best_s is None or s > best_s:
                best, best_s = c, s
        if best:
            break
    if not best:
        return None
    c, e = best, _energy(best)
    lo_e, hi_e = min(_energy(t) for t in recent), max(_energy(t) for t in recent)
    n = len(recent)
    if kind == "up":
        why = [f"Energy has sat around {level:.0f} for the last {n} tracks. This lifts it to {e:.0f} "
               f"if the room is ready for more." if hi_e - lo_e <= 1.5 else
               f"Lifts the energy from about {level:.0f} to {e:.0f} here, if the floor is ready for a push."]
    else:
        why = [f"After {n} high-energy tracks ({lo_e:.0f}–{hi_e:.0f}), this gives the floor a breather at {e:.0f}."
               if lo_e >= 6.5 else
               f"Brings the energy down from about {level:.0f} to {e:.0f}, if you need to slow things down."]
    ka = key_compat(a.get("camelot"), c.get("camelot"))
    diff = c["bpm"] - a["bpm"]
    mix = f"Mixes out of “{_short(a)}”: {a.get('camelot') or '?'} → {c.get('camelot') or '?'}" \
          + (" ✓" if ka >= 0.9 else " (close key)" if ka >= 0.5 else " (key clash, mix it short)") \
          + (f", {diff:+.0f} BPM" if abs(diff) >= 1 else ", same BPM")
    why.append(mix + ".")
    if b:
        kb = key_compat(c.get("camelot"), b.get("camelot"))
        why.append(f"Leads back into “{_short(b)}” ({c.get('camelot') or '?'} → {b.get('camelot') or '?'} ✓)."
                   if kb >= 0.9 else
                   f"Doesn't sit as well in key before “{_short(b)}”: drag it somewhere else, or mix out quickly.")
    why += c.get("why") or []
    if c.get("energy_estimated"):
        why.append("Energy is estimated from its BPM and playlist names.")
    return {"kind": kind, "after": a["uid"], "before": b["uid"] if b else None,
            "track": {k: v for k, v in c.items() if k not in ("comments",)}, "why": why}


def suggest(order: list[dict], pool: list[dict], budget: int = IDEA_BUDGET) -> list[dict]:
    """Ideas for spots in the set: one track to lift the energy and one to bring it down,
    spread through the set until they add up to about `budget` seconds of extra music."""
    gaps = list(range(IDEA_EVERY - 1, len(order), IDEA_EVERY))
    if not gaps or not pool:
        return []
    durations = sorted(_played(t) for t in order if _played(t)) or [240]
    need = max(1, -(-budget // int(statistics.median(durations))))          # spots needed, rounded up
    step = max(1, len(gaps) // need)
    ranked = gaps[::step] + [g for g in gaps if g not in gaps[::step]]       # spread out first, then the rest
    taken = {_song_key(t) for t in order} | {_file_of(t) for t in order}
    ideas, spent = [], 0.0
    for i in ranked:
        if spent >= budget:
            break
        a, b = order[i], order[i + 1] if i + 1 < len(order) else None
        recent = order[max(0, i - IDEA_EVERY + 1): i + 1]
        spot = [x for x in (_idea_for(a, b, recent, k, pool, taken) for k in ("up", "down")) if x]
        for x in spot:
            taken |= {_song_key(x["track"]), _file_of(x["track"])}
        if spot:
            ideas += spot
            spent += max(_played(x["track"]) for x in spot)
    pos = {t["uid"]: n for n, t in enumerate(order)}
    return sorted(ideas, key=lambda x: (pos[x["after"]], x["kind"] != "up"))
