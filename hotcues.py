"""Automatic hot cues from a track's beat grid, phrases and vocals (Analyze & Prep tab).

Every pad has one job, the same on every song, and stays empty when the song has no such moment:
A start (the first downbeat), B mix in (16 bars before the drop, 8 with a short intro), C drop, D breakdown,
E second drop, F mix out. G and H are left free. A song without a drop gets bars 1, 9, 17 and 25 on A to D instead.
Every cue is on a bar line and at least 4 bars from the next. Each pad has rekordbox's own color for it. Why this
layout, and how it compares with hand-placed cues: research/hotcues/hot-cue-research.md, section 6.

Each cue: {"pad": "A"-"H", "start": seconds, "name": short label, "color": rekordbox hot cue colour index,
"rgb": "#rrggbb", "auto": True}. A hot cue loop also has "end" (seconds): any length, not only whole beats.
"""
from __future__ import annotations

PADS = "ABCDEFGH"
MIN_GAP_BARS = 4

PALETTE = [  # rekordbox's hot cue palette (index, rgb): what a cue may have, older ones included
    (1, "#305aff"), (2, "#5073ff"), (3, "#508cff"), (4, "#50a0ff"), (5, "#50b4ff"), (6, "#50b0f2"),
    (7, "#50aee8"), (8, "#45acdb"), (9, "#00e0ff"), (10, "#19daf0"), (11, "#32d2e6"), (12, "#21b4b9"),
    (13, "#20aaa0"), (14, "#1fa392"), (15, "#19a08c"), (16, "#14a584"), (17, "#14aa7d"), (18, "#10b176"),
    (19, "#30d26e"), (20, "#37de5a"), (21, "#3ceb50"), (22, "#28e214"), (23, "#7dc13d"), (24, "#8cc832"),
    (25, "#9bd723"), (26, "#a5e116"), (27, "#a5dc0a"), (28, "#aad208"), (29, "#b4c805"), (30, "#b4be04"),
    (31, "#bab404"), (32, "#c3af04"), (33, "#e1aa00"), (34, "#ffa000"), (35, "#ff9600"), (36, "#ff8c00"),
    (37, "#ff7500"), (38, "#e0641b"), (39, "#e0461e"), (40, "#e0301e"), (41, "#e02823"), (42, "#e62828"),
    (43, "#ff376f"), (44, "#ff2d6f"), (45, "#ff127b"), (46, "#f51e8c"), (47, "#eb2da0"), (48, "#e637b4"),
    (49, "#de44cf"), (50, "#de448d"), (51, "#e630b4"), (52, "#e619dc"), (53, "#e600ff"), (54, "#dc00ff"),
    (55, "#cc00ff"), (56, "#b432ff"), (57, "#b93cff"), (58, "#c542ff"), (59, "#aa5aff"), (60, "#aa72ff"),
    (61, "#8272ff"), (62, "#6473ff"),
]
RGB = dict(PALETTE)
# the color rekordbox gives a cue on each pad (its "Colorful" setting, the default), and what the editor offers
PAD_COLOR = {"A": 43, "B": 8, "C": 23, "D": 60, "E": 19, "F": 38, "G": 1, "H": 32}
CHOICES = [{"color": c, "rgb": RGB[c], "name": name, "pad": pad} for c, name, pad in (
    (43, "Pink", "A"), (8, "Light blue", "B"), (23, "Olive green", "C"), (60, "Purple", "D"), (19, "Green", "E"),
    (38, "Orange", "F"), (1, "Blue", "G"), (32, "Gold", "H"), (22, "Bright green", None))]


def _grid(r: dict) -> tuple[float, float] | None:
    """(first downbeat, seconds per bar) from the analysis."""
    secs = r.get("sections") or []
    bpm = float((secs[0] if secs else {}).get("bpm") or r.get("bpm") or 0)
    if bpm <= 0 or r.get("downbeat") is None:
        return None
    return float(r["downbeat"]), 4 * 60.0 / bpm


def _bars(r: dict):
    """(first downbeat, seconds per bar, number of bars, [(bar, phrase kind)]), or None when it can't have cues."""
    g = _grid(r)
    if not g:
        return None
    d0, bar = g
    duration = float(r.get("duration") or 0)
    last = int((duration - d0) / bar) if duration > d0 else 0
    if last < 8:
        return None
    phrases = sorted(r.get("phrases") or [], key=lambda p: p["start"])
    return d0, bar, last, [(_to_bar(p["start"], d0, bar, last), p["kind"]) for p in phrases]


def _to_bar(t: float, d0: float, bar: float, last: int) -> int:
    return max(0, min(last - 1, round((float(t) - d0) / bar)))


def auto(r: dict) -> list[dict]:
    """Hot cues for one analyzed track (the analysis as the Analyze tab keeps it)."""
    f = _bars(r)
    if not f:
        return []
    d0, bar, last, ph = f
    first = lambda kind, start: next((b for b, k in ph if k == kind and b >= start), None)  # noqa: E731
    drop = first("Chorus", MIN_GAP_BARS)
    cand: list[tuple[str, int | None, str]] = [("A", 0, "Start")]       # (pad, bar, name), most important first
    if drop is not None:
        brk = first("Down", drop + 8)
        cand += [("C", drop, "Drop"),
                 ("B", next((drop - n for n in (16, 8) if drop - n >= MIN_GAP_BARS), None), "Mix in"),
                 ("D", brk, "Break"), ("E", first("Chorus", brk) if brk is not None else None, "Drop 2")]
    else:
        cand += [(pad, b, f"Bar {b + 1}") for pad, b in (("B", 8), ("C", 16), ("D", 24)) if b <= last - 16]
    # mixing out: where the last chorus ends, or the outro when that's already the breakdown
    peak = max((i for i, (_, k) in enumerate(ph) if k == "Chorus"), default=None)
    outs = [ph[peak + 1][0]] if peak is not None and peak + 1 < len(ph) else []
    outs += [b for b, k in reversed(ph) if k == "Outro"][:1]
    latest = max(b for _, b, _ in cand if b is not None)
    cand.append(("F", next((b for b in outs if b >= latest + MIN_GAP_BARS), None), "Mix out"))

    picked: dict[str, tuple[int, str]] = {}
    for pad, b, name in cand:
        if b is not None and b < last and all(abs(b - x) >= MIN_GAP_BARS for x, _ in picked.values()):
            picked[pad] = (b, name)
    return [{"pad": pad, "start": round(d0 + b * bar, 3), "name": name, "color": PAD_COLOR[pad],
             "rgb": RGB[PAD_COLOR[pad]], "auto": True} for pad, (b, name) in sorted(picked.items())]


def was_auto(r: dict) -> set[tuple]:
    """(start, name, color) of the automatic cues up to 1.1.2. Changing one cue saved all of them, so a saved set can
    still hold some that nobody chose. shortcut: a cue you give the very same place, name and old color counts as one of
    these while "Hot cues" is off; drop this once no saved set is older than 1.1.3."""
    f = _bars(r)
    if not f:
        return set()
    d0, bar, last, ph = f
    drop = next((b for b, k in ph if k == "Chorus" and b >= 4), None)
    old = [(0, "Start", 22)] + [(b, f"Bar {b + 1}", 1) for b in (8, 16, 24, 32)]
    if drop is not None:
        old += [(drop, "Drop", 42), (drop - 8, "-8", 9), (drop + 8, "+8", 9)]
        old += [(drop - n, f"-{n}", 1) for n in (16, 24, 32, 40)]
        brk = next((b for b, k in ph if b >= drop + 8 and k == "Down"), None)
        old += [(brk, "Break", 56)] if brk is not None else []
        old += [(b, "Drop 2", 42) for b, k in ph if brk is not None and b > brk and k == "Chorus"][:1]
    old += [(b, "Outro", 36) for b, k in reversed(ph) if k == "Outro"][:1]
    old += [(_to_bar(v["start"], d0, bar, last), "Vocal", 33)
            for v in sorted(r.get("vocals") or [], key=lambda v: v["start"])[:1]]
    return {(round(d0 + b * bar, 2), name, color) for b, name, color in old}


def clean(cues: list[dict], duration: float) -> list[dict]:
    """Hot cues placed or changed by hand: one per pad, inside the track, tidy fields."""
    out, seen = [], set()
    for c in cues:
        pad = str(c.get("pad") or "").upper()
        if pad not in PADS or pad in seen:
            raise ValueError("Each pad (A–H) can hold one cue.")
        t = float(c["start"])
        if not (0 <= t <= duration):
            raise ValueError("A cue is outside the track.")
        col = int(c.get("color") or 22)
        if col not in RGB:
            col = 22
        seen.add(pad)
        cue = {"pad": pad, "start": round(t, 3), "name": str(c.get("name") or "")[:24], "color": col,
               "rgb": RGB[col], "auto": bool(c.get("auto"))}
        if c.get("end") is not None:
            end = min(float(c["end"]), duration)        # a loop dragged past the end stops at the end
            if end < t + 0.02:
                raise ValueError("A loop has to end after it starts.")
            cue["end"] = round(end, 3)
        out.append(cue)
    return sorted(out, key=lambda c: c["pad"])


def beat_loop_size(start: float, end: float, bpm: float | None) -> int:
    """rekordbox's loop length code: beats as a fraction n/d packed as (n << 16) | d, e.g. 8 beats = 8/1,
    a quarter beat = 1/4, 1.5 beats = 3/2; 0 for a loop that isn't a whole number of 32nd beats."""
    if not bpm or bpm <= 0:
        return 0
    beats = (end - start) * bpm / 60.0
    for d in (1, 2, 4, 8, 16, 32):
        n = round(beats * d)
        if n > 0 and abs(n / d - beats) < 0.002:
            return (n << 16) | d
    return 0


# rekordbox's library stores hot cue A-H as Kind 1, 2, 3, 5, 6, 7, 8, 9 (4 is a saved loop, 0 a memory cue)
KIND = {"A": 1, "B": 2, "C": 3, "D": 5, "E": 6, "F": 7, "G": 8, "H": 9}
