"""Automatic hot cues from a track's beat grid, phrases and vocals (Analyze & Prep tab).

The layout follows how DJs cue a track for mixing it in, and was checked against the hot cues already in a real
rekordbox library (1,766 hand-cued tracks):
- 95% of cues sit on a downbeat and 84% on the track's 8-bar lines;
- pad A is the first downbeat about three times in four;
- most cues are in the intro: the drop, and 8 and 16 bars before it, are the commonest after the first beat.

So, in order of importance: the first downbeat, the first drop, 8 bars before it, 16 bars before it (32 for a
long intro), the breakdown after the drop, the second drop, 8 bars after the drop, the outro (for mixing out),
and where the vocal comes in. Every cue is on a bar line and at least 4 bars from the next. Without a drop (no
Chorus phrase, or no phrases at all) the intro gets a ladder every 8 bars, like the hand-cued tracks without
phrase analysis. Pads are filled left to right through the track (A first), and H is left free for your own.

Each cue: {"pad": "A"-"H", "start": seconds, "name": short label, "color": rekordbox hot cue colour index,
"rgb": "#rrggbb", "auto": True}. A hot cue loop also has "end" (seconds): any length, not only whole beats.
"""
from __future__ import annotations

PADS = "ABCDEFGH"
MAX_AUTO = 7                       # A-G; H stays free
MIN_GAP_BARS = 4

PALETTE = [  # rekordbox's hot cue palette (index, rgb); auto cues use 22 green, 1 / 9 blue, 42 red, 56 purple, 36 orange, 33 yellow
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


def _grid(r: dict) -> tuple[float, float] | None:
    """(first downbeat, seconds per bar) from the analysis."""
    secs = r.get("sections") or []
    bpm = float((secs[0] if secs else {}).get("bpm") or r.get("bpm") or 0)
    if bpm <= 0 or r.get("downbeat") is None:
        return None
    return float(r["downbeat"]), 4 * 60.0 / bpm


def auto(r: dict) -> list[dict]:
    """Hot cues for one analyzed track (the analysis as the Analyze tab keeps it)."""
    g = _grid(r)
    if not g:
        return []
    d0, bar = g
    duration = float(r.get("duration") or 0)
    last_bar = int((duration - d0) / bar) if duration > d0 else 0
    if last_bar < 8:
        return []
    to_bar = lambda t: max(0, min(last_bar - 1, round((float(t) - d0) / bar)))  # noqa: E731
    phrases = sorted(r.get("phrases") or [], key=lambda p: p["start"])
    ph = [(to_bar(p["start"]), p["kind"]) for p in phrases]

    cand: list[tuple[int, int, str, int]] = [(0, 0, "Start", 22)]       # (priority, bar, name, colour)
    drop = next((b for b, k in ph if k == "Chorus" and b >= 4), None)
    if drop is not None:
        cand.append((1, drop, "Drop", 42))
        # counting into the drop every 8 bars, nearest first (how hand-cued intros look)
        for n, back in enumerate(range(8, min(drop, 40) + 1, 8)):
            if drop - back >= 4:
                cand.append((2 + n, drop - back, f"-{back}", 9 if back == 8 else 1))
        cand.append((3, drop + 8, "+8", 9))
        brk = next((b for b, k in ph if b >= drop + 8 and k == "Down"), None)
        if brk is not None:
            cand.append((7, brk, "Break", 56))
            drop2 = next((b for b, k in ph if b > brk and k == "Chorus"), None)
            if drop2 is not None:
                cand.append((7, drop2, "Drop 2", 42))
    else:
        for n, b in enumerate((8, 16, 24, 32)):
            if b <= last_bar - 16:
                cand.append((2 + n, b, f"Bar {b + 1}", 1))
        hook = next((b for b, k in ph if k == "Chorus"), None)
        if hook is not None:
            cand.append((1, hook, "Hook", 42))
    outro = next((b for b, k in reversed(ph) if k == "Outro"), None)
    if outro is not None and outro > (drop or 0) + 8:
        cand.append((8, outro, "Outro", 36))
    vocals = sorted(r.get("vocals") or [], key=lambda v: v["start"])
    if vocals:
        vb = to_bar(vocals[0]["start"])
        if vb > 0 and (drop is None or vb < drop):
            cand.append((6, vb, "Vocal", 33))

    picked: list[tuple[int, str, int]] = []
    for pri, b, name, col in sorted(cand, key=lambda c: (c[0], c[1])):
        if len(picked) >= MAX_AUTO or not (0 <= b < last_bar):
            continue
        if all(abs(b - pb) >= MIN_GAP_BARS for pb, _, _ in picked):
            picked.append((b, name, col))
    picked.sort()
    return [{"pad": PADS[i], "start": round(d0 + b * bar, 3), "name": name, "color": col,
             "rgb": RGB.get(col, "#28e214"), "auto": True} for i, (b, name, col) in enumerate(picked)]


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
