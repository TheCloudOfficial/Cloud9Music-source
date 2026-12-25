"""Serato DJ's analysis inside a music file: beat grid, hot cues (with colours and names) and loops.

Serato keeps these in the file's own tags, as ID3 "GEOB" frames (MP3, and the ID3 chunk of WAV / AIFF):
- "Serato Tempo Map" (Serato DJ 4 and later): a header, then one tempo entry. Laid out exactly like the ones
  Serato 5 writes, with only the first downbeat (seconds) and the BPM changed.
- "Serato BeatGrid" (Serato DJ 1-3, Scratch Live): one terminal marker (first downbeat, BPM).
- "Serato Markers2" (every version): base64 of COLOR / CUE / LOOP / BPMLOCK entries.

Times are on Serato's own timeline: for an MP3 it starts the audio earlier than this app's decoder does, by
the file's gapless-header delay (beatgrid.mp3_trim), the same as rekordbox.
"""
from __future__ import annotations

import base64
import struct

SERATO_MP3_EXTRA = 0.0            # Serato's own analysis puts beats ~31 ms after the kick (checked on 21 MP3s), and
                                  # the user saw its own grid sit late, so ours goes on the kick: same timing as rekordbox
WAV_SHIFT = 0.0                   # WAV / AIFF: no decoder delay (to confirm in Serato)
DESCS = ("Serato Tempo Map", "Serato BeatGrid", "Serato Markers2")


def shift_for(path: str) -> float:
    import beatgrid
    if path.lower().endswith(".mp3"):
        return beatgrid.mp3_trim(path) + SERATO_MP3_EXTRA
    return WAV_SHIFT


def tempo_map(first: float, bpm: float) -> bytes:
    """Serato 4/5 tempo map for one steady tempo starting at the first downbeat."""
    return (b"\x02\x00\x00\x01" + struct.pack(">d", first) + struct.pack(">I", 1) + struct.pack(">d", 0.0)
            + struct.pack(">d", bpm) + struct.pack(">d", 0.25) + b"\x01" + b"\x00" * 8)


def beatgrid_legacy(first: float, bpm: float) -> bytes:
    """Serato 1-3 beat grid: one terminal marker (position, BPM) and a footer byte."""
    return b"\x01\x00" + struct.pack(">I", 1) + struct.pack(">f", first) + struct.pack(">f", bpm) + b"\x00"


def _entry(name: str, data: bytes) -> bytes:
    return name.encode("ascii") + b"\x00" + struct.pack(">I", len(data)) + data


def _rgb(hexcolor: str | None, default: str = "#cc0000") -> bytes:
    h = (hexcolor or default).lstrip("#")[-6:]
    return bytes.fromhex(h if len(h) == 6 else default.lstrip("#"))


def markers2(cues: list[dict], track_color: str = "#ffffff", lock: bool = True) -> bytes:
    """cues: [{index 0-7, start, end?, name, rgb}] in seconds on Serato's timeline. A cue with an end is a loop."""
    body = _entry("COLOR", b"\x00" + _rgb(track_color))
    for c in cues:
        name = (c.get("name") or "").encode("utf-8") + b"\x00"
        start = struct.pack(">I", max(0, int(round(c["start"] * 1000))))
        if c.get("end") is None:
            body += _entry("CUE", b"\x00" + bytes([c["index"]]) + start + b"\x00" + _rgb(c.get("rgb")) + b"\x00\x00" + name)
        else:
            end = struct.pack(">I", max(0, int(round(c["end"] * 1000))))
            body += _entry("LOOP", b"\x00" + bytes([c["index"]]) + start + end + b"\xff\xff\xff\xff"
                           + b"\x00\x27\xaa\xe1" + b"\x00" + b"\x00" + name)
    body += _entry("BPMLOCK", b"\x01" if lock else b"\x00")   # locked: Serato keeps this grid
    return wrap_markers2(body)


def wrap_markers2(body: bytes) -> bytes:
    """Entries -> the Markers2 frame: version, base64 in lines of 72, at least 470 bytes."""
    payload = b"\x01\x01" + body + b"\x00"
    payload += b"\x00" * (-len(payload) % 3)                       # whole base64 groups: no "=" padding
    b64 = base64.b64encode(payload)
    lines = b"\n".join(b64[i:i + 72] for i in range(0, len(b64), 72))
    data = b"\x01\x01" + lines
    return data + b"\x00" * max(0, 470 - len(data))                 # Serato's frames are at least 470 bytes


def read_markers2(data: bytes) -> list[tuple[str, bytes]]:
    """The entries of a Markers2 frame (for checks)."""
    b64 = data[2:].split(b"\x00")[0].replace(b"\n", b"")
    raw = base64.b64decode(b64 + b"=" * (-len(b64) % 4))[2:]
    out, i = [], 0
    while i < len(raw) and raw[i] != 0:
        j = raw.index(b"\x00", i)
        name = raw[i:j].decode("ascii")
        n = struct.unpack(">I", raw[j + 1:j + 5])[0]
        out.append((name, raw[j + 5:j + 5 + n]))
        i = j + 5 + n
    return out


def frames(r: dict, path: str, cues: list[dict], lock: bool = True) -> dict[str, bytes] | None:
    """The three frames for one analyzed track (r: the Analyze & Prep result), or None without a steady grid.
    cues: the app's hot cues (pad A-H, start, end?, name, rgb), on the app's timeline."""
    secs = r.get("sections") or []
    if len(secs) != 1 or not r.get("bpm") or r.get("downbeat") is None:
        return None
    bpm, shift = float(r["bpm"]), shift_for(path)
    first = float(r["downbeat"]) + shift
    period = 60.0 / bpm
    while first - 4 * period >= 0:            # the first downbeat in the track, like Serato's own
        first -= 4 * period
    sc = [{"index": "ABCDEFGH".index(c["pad"]), "start": c["start"] + shift,
           "end": (c["end"] + shift) if c.get("end") is not None else None,
           "name": c.get("name") or "", "rgb": c.get("rgb")} for c in cues if c.get("pad") in "ABCDEFGH"]
    return {"Serato Tempo Map": tempo_map(first, bpm), "Serato BeatGrid": beatgrid_legacy(first, bpm),
            "Serato Markers2": markers2(sc, lock=lock)}


def write(path: str, fr: dict[str, bytes]) -> None:
    """Put the frames into the file's ID3 tag (MP3, WAV, AIFF), replacing Serato's older ones. Audio untouched."""
    import mutagen
    from mutagen.id3 import GEOB, ID3
    f = mutagen.File(path)
    if f is None:
        raise ValueError("Not an audio file this app can tag")
    if f.tags is None:
        f.add_tags()
    tags = f.tags if isinstance(f.tags, ID3) else None
    if tags is None:
        raise ValueError("Serato tags for this file type aren't supported yet (MP3, WAV and AIFF are)")
    for desc, data in fr.items():
        tags.delall(f"GEOB:{desc}")
        tags.add(GEOB(encoding=0, mime="application/octet-stream", filename="", desc=desc, data=data))
    f.save(v2_version=4) if path.lower().endswith(".mp3") else f.save()
