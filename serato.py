"""Serato DJ (Pro, Lite, and older Scratch Live): crates of your songs, and the songs in Serato's library.

Serato keeps one library per drive: `~/Music/_Serato_` for songs on this Mac and `/Volumes/<drive>/_Serato_` for
songs on that drive. Each holds `database V2` (every song Serato knows) and `Subcrates/*.crate` (one file per
crate, listing its songs). Paths are stored without the leading "/", and relative to the drive's root on a
drive. All of it is tagged records: a 4-letter tag, a 4-byte big-endian length, then the value (text is UTF-16).

Sending a crate: Serato must be closed. The library file, the crate order and any crate being replaced are
backed up first (Undo puts them back); songs not in Serato's library yet are added with what the app knows (title,
artist, genre, BPM, key, length), and Serato reads the rest itself. Crates go under a "Cloud9Music" parent crate.
"""
from __future__ import annotations

import json
import os
import shutil
import struct
import subprocess
import time
from pathlib import Path

DB_HEADER = "2.0/Serato Scratch LIVE Database"
CRATE_HEADER = "1.0/Serato ScratchLive Crate"
COLUMNS = [("song", "250"), ("artist", "250"), ("bpm", "30"), ("key", "30"), ("album", "250"), ("length", "250"),
           ("comment", "250")]
PARENT = "Cloud9Music"
MAIN = Path.home() / "Music" / "_Serato_"          # songs on this Mac (tests point this elsewhere)


def tagged(path: str, before: os.stat_result) -> None:
    """After this file's tags were written: app.py points it at GridStore.file_changed, so hand-made grids still fit."""


class SendError(Exception):
    pass


# ---------------------------------------------------------------- the record format
def _rec(tag: str, payload: bytes) -> bytes:
    return tag.encode("ascii") + struct.pack(">I", len(payload)) + payload


def _txt(s: str) -> bytes:
    return str(s).encode("utf-16-be")


def _walk(buf: bytes):
    i = 0
    while i + 8 <= len(buf):
        n = struct.unpack(">I", buf[i + 4:i + 8])[0]
        yield buf[i:i + 4].decode("latin1"), buf[i + 8:i + 8 + n], buf[i:i + 8 + n]
        i += 8 + n


def crate_tracks(data: bytes) -> list[str]:
    return [dict((t, v) for t, v, _ in _walk(v))["ptrk"].decode("utf-16-be")
            for t, v, _ in _walk(data) if t == "otrk"]


def library_paths(data: bytes) -> set[str]:
    out = set()
    for t, v, _ in _walk(data):
        if t == "otrk":
            f = dict((tt, vv) for tt, vv, _ in _walk(v)).get("pfil")
            if f:
                out.add(f.decode("utf-16-be"))
    return out


# ---------------------------------------------------------------- where a song belongs
def library_for(path: str) -> tuple[Path, str]:
    """(the _Serato_ folder that holds this song, its path as Serato stores it there)."""
    p = os.path.realpath(path)
    parts = p.split("/")
    if p.startswith("/Volumes/") and len(parts) > 3:
        return Path("/", parts[1], parts[2], "_Serato_"), "/".join(parts[3:])
    return MAIN, p.lstrip("/")


def _drive_away(path: str) -> bool:
    parts = path.split("/")
    return path.startswith("/Volumes/") and len(parts) > 3 and not os.path.isdir("/".join(parts[:3]))


def running() -> bool:
    return subprocess.run(["pgrep", "-if", r"Serato DJ|ScratchLIVE|Serato Scratch"],
                          capture_output=True).returncode == 0


# ---------------------------------------------------------------- building records
def _crate(paths: list[str]) -> bytes:
    out = _rec("vrsn", _txt(CRATE_HEADER))
    for name, width in COLUMNS:
        out += _rec("ovct", _rec("tvcn", _txt(name)) + _rec("tvcw", _txt(width)))
    for p in paths:
        out += _rec("otrk", _rec("ptrk", _txt(p)))
    return out


def _track(path: str, rel: str, meta: dict) -> bytes:
    """A library entry, laid out like the ones Serato writes. Serato fills in anything left out."""
    st = os.stat(path)
    now = int(time.time())
    meta = dict(meta)
    try:                                                     # exact length, bitrate, sample rate, year: from the file
        import mutagen
        mf = mutagen.File(path, easy=True)
        info = getattr(mf, "info", None)
        if info and getattr(info, "length", None):
            meta["duration"] = info.length
        if info and getattr(info, "bitrate", None):
            meta["bitrate"] = info.bitrate
        if info and getattr(info, "sample_rate", None):
            meta["sample_rate"] = info.sample_rate
        year = ((mf.get("date") or [""])[0] if mf else "")[:4]
        if year.isdigit():
            meta["year"] = year
    except Exception:  # noqa: BLE001 - Serato reads what's missing itself
        pass
    f = [("ttyp", _txt(Path(path).suffix.lstrip(".").lower())), ("pfil", _txt(rel)),
         ("tsng", _txt(meta.get("title") or Path(path).stem))]
    for tag, key in (("tart", "artist"), ("talb", "album"), ("tgen", "genre")):
        if meta.get(key):
            f.append((tag, _txt(meta[key])))
    if meta.get("duration"):
        d = float(meta["duration"])
        f.append(("tlen", _txt(f"{int(d // 60):02d}:{d % 60:05.2f}")))
    f.append(("tsiz", _txt(f"{st.st_size / 1048576:.1f}MB")))
    if meta.get("bitrate"):
        f.append(("tbit", _txt(f"{meta['bitrate'] / 1000:.1f}kbps")))
    if meta.get("sample_rate"):
        f.append(("tsmp", _txt(f"{meta['sample_rate'] / 1000:g}k")))
    if meta.get("bpm"):
        f.append(("tbpm", _txt(f"{float(meta['bpm']):.2f}")))
    if meta.get("year"):
        f.append(("ttyr", _txt(meta["year"])))
    f.append(("tadd", _txt(str(now))))
    if meta.get("key"):
        f.append(("tkey", _txt(meta["key"])))
    f += [("uadd", struct.pack(">I", now)), ("utme", struct.pack(">I", int(st.st_mtime) & 0xFFFFFFFF)),
          ("ufsb", struct.pack(">I", st.st_size & 0xFFFFFFFF)), ("utpc", struct.pack(">I", 0))]
    f += [(b, b"\x00") for b in ("bhrt", "bmis", "bply", "blop", "bitu", "bovc", "bcrt", "biro", "bwlb", "bwll",
                                 "buns", "bbgl", "bkrk")]
    return _rec("otrk", b"".join(_rec(t, v) for t, v in f))


def _order(pref: bytes | None, names: list[str]) -> bytes:
    """neworder.pref with these crates listed (it keeps Serato's crate order)."""
    text = pref.decode("utf-16-be") if pref else "[begin record]\n[end record]\n"
    lines = text.splitlines()
    missing = [f"[crate]{n}" for n in names if f"[crate]{n}" not in lines]
    end = lines.index("[end record]") if "[end record]" in lines else len(lines)
    lines[end:end] = missing
    return ("\n".join(lines) + "\n").encode("utf-16-be")


def crate_name(name: str) -> str:
    """A crate's file name: Serato puts a sub-crate under its parent with '%%'."""
    safe = "".join("-" if c in '/\\:*?"<>|%' else c for c in name).strip(" .") or "Cloud9 crate"
    return f"{PARENT}%%{safe}"


# ---------------------------------------------------------------- send and undo
def send_crate(name: str, songs: list[dict], data_dir: Path) -> dict:
    """songs: [{path, title, artist, genre, bpm, key, duration}]. One crate, written into each drive's library."""
    if running():
        raise SendError("Serato DJ is open. Quit it first: it rewrites its library when it closes.")
    groups: dict[Path, list[tuple[str, dict]]] = {}
    missing = []
    for s in songs:
        p = s.get("path")
        if not p or not os.path.isfile(p):
            missing.append(s.get("title") or os.path.basename(p or "?"))
            continue
        root, rel = library_for(p)
        groups.setdefault(root, []).append((rel, s))
    if not groups:
        raise SendError("None of these songs' files are on this Mac or a connected drive.")
    if not MAIN.exists():                                    # Serato makes it the first time it opens
        raise SendError("Serato DJ isn't set up on this Mac yet: open it once, then try again.")
    cname = crate_name(name)
    stamp = time.strftime("%Y-%m-%d %H.%M.%S") + f".{time.time_ns() % 10**9:09d}"   # two sends never share a backup
    bdir = data_dir / "serato-backups" / stamp
    manifest = {"created": time.time(), "crate": cname, "files": [], "new_files": [], "new_dirs": []}
    report = {"crate": f"{PARENT} › {cname.split('%%', 1)[1]}", "songs": 0, "added": 0, "libraries": [],
              "missing": missing, "backup": str(bdir)}
    bdir.mkdir(parents=True, exist_ok=True)
    plans = []                                               # build everything first, write after
    for root, items in groups.items():
        dbf, pref_f, sub = root / "database V2", root / "neworder.pref", root / "Subcrates"
        crate_f, parent_f = sub / f"{cname}.crate", sub / f"{PARENT}.crate"
        db = dbf.read_bytes() if dbf.exists() else _rec("vrsn", _txt(DB_HEADER))
        known = library_paths(db)
        rels = list(dict.fromkeys(rel for rel, _ in items))
        added = b"".join(_track(s["path"], rel, s) for rel, s in {r: s for r, s in items}.items() if rel not in known)
        plans.append((root, dbf, pref_f, sub, crate_f, parent_f, db + added, sum(1 for r in rels if r not in known),
                      _order(pref_f.read_bytes() if pref_f.exists() else None, [PARENT, cname]), _crate(rels)))
        report["songs"] += len(rels)
        report["libraries"].append("this Mac" if root == MAIN else root.parent.name)
    try:
        for root, dbf, pref_f, sub, crate_f, parent_f, db, n_added, pref, crate in plans:
            if not root.exists():
                manifest["new_dirs"].append(str(root))
            sub.mkdir(parents=True, exist_ok=True)
            for f in (dbf, pref_f, crate_f):
                if f.exists():
                    saved = f"{len(manifest['files']):03d}_{f.name}"
                    shutil.copy2(f, bdir / saved)
                    manifest["files"].append([str(f), saved])
                else:
                    manifest["new_files"].append(str(f))
            if not parent_f.exists():
                manifest["new_files"].append(str(parent_f))
                _atomic(parent_f, _crate([]))
            _atomic(dbf, db)
            _atomic(crate_f, crate)
            _atomic(pref_f, pref)
            report["added"] += n_added
    finally:
        (bdir / "manifest.json").write_text(json.dumps(manifest))
    return report


def _atomic(f: Path, data: bytes) -> None:
    tmp = f.with_name(f.name + ".c9tmp")
    tmp.write_bytes(data)
    tmp.replace(f)


def last_backup(data_dir: Path) -> Path | None:
    root = data_dir / "serato-backups"
    done = sorted(d for d in root.iterdir() if (d / "manifest.json").exists()) if root.exists() else []
    return done[-1] if done else None


def undo(data_dir: Path) -> dict:
    """Put Serato's files back as they were before the last send."""
    if running():
        raise SendError("Serato DJ is open. Quit it first, then undo.")
    bdir = last_backup(data_dir)
    if not bdir:
        raise SendError("There's nothing to undo.")
    m = json.loads((bdir / "manifest.json").read_text())
    if m.get("kind") == "analysis":
        failed, restored = _undo_analysis(m, data_dir)
        if failed:
            _atomic(bdir / "manifest.json", json.dumps({**m, "tags": failed}).encode())
            raise SendError(f"Undo restored {restored} of {restored + len(failed)} files. It couldn't restore: "
                            f"{', '.join(os.path.basename(p) for p in failed)}. Make them writable or connect "
                            "their drive, then use Undo again.")
        shutil.rmtree(bdir, ignore_errors=True)
        return {"undone": m["crate"], "kind": "analysis"}
    for orig, saved in m["files"]:
        shutil.copy2(bdir / saved, orig)
    for f in m["new_files"]:
        Path(f).unlink(missing_ok=True)
    for d in m.get("new_dirs", []):
        shutil.rmtree(d, ignore_errors=True)                  # a library the send created on a drive
    shutil.rmtree(bdir, ignore_errors=True)
    return {"undone": m["crate"]}


# ---------------------------------------------------------------- reading your crates (Analyze & Prep source)
def libraries() -> list[Path]:
    """Every Serato library: this Mac's, then each connected drive's."""
    out = [MAIN] if MAIN.exists() else []
    vols = Path("/Volumes")
    for v in sorted(vols.iterdir()) if vols.exists() else []:
        lib = v / "_Serato_"
        if os.path.isdir(lib) and lib.resolve() != MAIN.resolve():   # False for a drive macOS keeps from the app
            out.append(lib)
    return out


def _abs(root: Path, rel: str) -> str:
    return "/" + rel if root == MAIN else str(root.parent / rel)


def crates() -> list[dict]:
    """[{id, name ("Parent › Child"), library, tracks, on_disk}] for every crate in every library."""
    out = []
    for root in libraries():
        for f in sorted((root / "Subcrates").glob("*.crate")):
            try:
                paths = [_abs(root, p) for p in crate_tracks(f.read_bytes())]
            except (OSError, ValueError, KeyError, struct.error):
                continue
            if not paths:                       # e.g. a parent crate that only holds subcrates
                continue
            out.append({"id": f"{root}|{f.name}", "name": f.stem.replace("%%", " › "),
                        "library": "this Mac" if root == MAIN else root.parent.name,
                        "tracks": len(paths), "on_disk": sum(os.path.isfile(p) for p in paths)})
    return out


def all_songs() -> list[str]:
    """Full paths of every song in every Serato library on this Mac and connected drives."""
    out = []
    for root in libraries():
        try:
            out += [_abs(root, p) for p in library_paths((root / "database V2").read_bytes())]
        except (OSError, ValueError, KeyError, struct.error):
            continue
    return out


def crate_files(crate_id: str) -> tuple[str, list[str]]:
    """(crate name, the songs' full paths) for a crate from crates()."""
    root_s, _, fname = crate_id.partition("|")
    root = Path(root_s)
    if root not in libraries() or "/" in fname or not fname.endswith(".crate"):
        raise ValueError("That crate isn't in a Serato library on this Mac or a connected drive.")
    f = root / "Subcrates" / fname
    if not f.is_file():
        raise ValueError("That crate isn't there any more. Pick another.")
    return f.stem.replace("%%", " › "), [_abs(root, p) for p in crate_tracks(f.read_bytes())]


# ---------------------------------------------------------------- analysis into the files (Analyze & Prep send)
def _frames_of(tags) -> dict[str, bytes]:
    return {fr.desc: bytes(fr.data) for fr in tags.getall("GEOB") if fr.desc in ("Serato Tempo Map", "Serato BeatGrid",
                                                                                    "Serato Markers2")}


def _send_file(path: str, r: dict, hot_cues: bool, ours: dict, saved: dict, report: dict) -> str | None:
    """One file's part of send_analysis: the reason it was skipped, or None once it is written."""
    import base64
    import mutagen
    import analysis
    import hotcues
    import seratotags as st
    from gridjobs import cues_of
    f = mutagen.File(path)
    old = _frames_of(f.tags) if f is not None and f.tags is not None and hasattr(f.tags, "getall") else {}
    text = {k: ([int(f.tags[k].encoding), list(f.tags[k].text)] if k in f.tags else None)
            for k in ("TBPM", "TKEY", "TCON")} \
        if f is not None and f.tags is not None and hasattr(f.tags, "getall") else {}
    # whose cues are in the file now: ours, as we left them, or yours (anything changed in Serato)
    mine_now = old.get("Serato Markers2")
    in_file = st.read_markers2(mine_now) if mine_now else []
    prev = ours.get(path) or {}
    theirs = []
    if mine_now and base64.b64encode(mine_now).decode() != prev.get("m2"):
        theirs = [(n, d) for n, d in in_file if n in ("CUE", "LOOP")]
    elif mine_now:                                       # unchanged since our last send: yours from then
        theirs = [(n, base64.b64decode(d)) for n, d in prev.get("keep", [])]
    taken = {(n, d[1]) for n, d in theirs}
    shift = st.shift_for(path)
    their_at = [struct.unpack(">I", d[2:6])[0] / 1000 - shift for n, d in theirs]
    bar = 240.0 / float(r["bpm"]) if r.get("bpm") else 0
    cues, kept = [], 0
    for c in cues_of(r, hot_cues):
        kind = "LOOP" if c.get("end") is not None else "CUE"
        if (kind, hotcues.PADS.index(c["pad"])) in taken or any(abs(c["start"] - y) < bar * 0.99 for y in their_at):
            kept += 1
            continue
        cues.append(c)
    fr = st.frames(r, path, cues)
    if fr is None:
        return "no single-tempo beat grid in this analysis"
    if in_file:                                          # your colour, cues and Flips go back in with the app's
        entries = st.read_markers2(fr["Serato Markers2"])
        colour = [e for e in in_file if e[0] == "COLOR"] or [e for e in entries if e[0] == "COLOR"]
        rest = [e for e in entries if e[0] != "COLOR"]
        other = [e for e in in_file if e[0] not in ("COLOR", "CUE", "LOOP", "BPMLOCK")]
        fr["Serato Markers2"] = st.wrap_markers2(b"".join(st._entry(n, d) for n, d in colour + theirs + rest + other))
    before = os.stat(path)
    saved[path] = {"frames": {k: base64.b64encode(v).decode() for k, v in old.items()}, "text": text}
    try:
        st.write(path, fr)
    except Exception:
        now = os.stat(path)
        if (now.st_mtime_ns, now.st_size) == (before.st_mtime_ns, before.st_size):
            del saved[path]                              # untouched: Undo must not try to rewrite it
        raise
    ours[path] = {"m2": base64.b64encode(fr["Serato Markers2"]).decode(),
                  "keep": [[n, base64.b64encode(d).decode()] for n, d in theirs]}
    try:
        analysis.write_tags(path, r.get("bpm"), r.get("key"), None)
    finally:
        tagged(path, before)
    report["hot_cues"] += len(cues)
    report["kept_yours"] += kept
    return None


def send_analysis(items: list[dict], data_dir: Path, hot_cues: bool = True) -> dict:
    """Write each analyzed track's beat grid (locked), hot cues, loops, BPM and key into its file, for Serato.
    Your colour, cues, loops and Flips in Serato stay: the app's cues go on free pads only, and never within a bar
    of yours."""
    import faults
    if running():
        raise SendError("Serato DJ is open. Quit it first: it rewrites cues in the files when it closes.")
    sent_f = data_dir / "sent-serato.json"
    ours = json.loads(sent_f.read_text()) if sent_f.exists() else {}      # path -> {m2: what we wrote, keep: yours}
    stamp = time.strftime("%Y-%m-%d %H.%M.%S") + f".{time.time_ns() % 10**9:09d}"
    bdir = data_dir / "serato-backups" / stamp
    bdir.mkdir(parents=True, exist_ok=True)
    manifest = {"created": time.time(), "kind": "analysis", "crate": f"analysis of {len(items)} tracks",
                "tags": {}, "sent_before": ours.copy()}
    report = {"sent": 0, "skipped": [], "hot_cues": 0, "kept_yours": 0, "backup": str(bdir)}
    seen = set()
    try:
        for it in items:
            path = it.get("path")
            label = it.get("title") or Path(path or "?").stem
            if not path or not os.path.isfile(path):
                why = "the file isn't on this Mac or a connected drive"
            elif Path(path).suffix.lower() not in (".mp3", ".wav", ".aif", ".aiff"):
                why = "Serato tags for this file type aren't supported yet"
            elif path in seen:                                   # a second write would replace what Undo restores
                continue
            else:
                seen.add(path)
                try:
                    why = _send_file(path, it.get("result") or {}, hot_cues, ours, manifest["tags"], report)
                except Exception as e:
                    why = faults.report(e)
            if why:
                report["skipped"].append({"title": label, "why": why})
            else:
                report["sent"] += 1
    finally:
        if manifest["tags"]:
            (bdir / "manifest.json").write_text(json.dumps(manifest))
            _atomic(sent_f, json.dumps(ours).encode())
        else:                                                    # nothing written: nothing to undo
            shutil.rmtree(bdir, ignore_errors=True)
    return report


def _undo_analysis(m: dict, data_dir: Path) -> tuple[dict[str, dict], int]:
    """Restore each file's tags: (manifest entries that couldn't be restored, files restored)."""
    import base64
    import faults
    import mutagen
    from mutagen.id3 import GEOB, TBPM, TCON, TKEY
    failed, restored = {}, 0
    for path, saved in m["tags"].items():
        try:
            before, f = os.stat(path), mutagen.File(path)
            if f.tags is None:
                f.add_tags()
            for desc in ("Serato Tempo Map", "Serato BeatGrid", "Serato Markers2"):
                f.tags.delall(f"GEOB:{desc}")
            for desc, b64 in saved["frames"].items():
                f.tags.add(GEOB(encoding=0, mime="application/octet-stream", filename="", desc=desc,
                                data=base64.b64decode(b64)))
            for k, cls in (("TBPM", TBPM), ("TKEY", TKEY), ("TCON", TCON)):
                f.tags.delall(k)
                if saved["text"].get(k) is not None:
                    enc, text = saved["text"][k]
                    f.tags.add(cls(encoding=enc, text=text))
            f.save(v2_version=4) if path.lower().endswith(".mp3") else f.save()
            tagged(path, before)
            restored += 1
        except Exception as e:
            if isinstance(e, FileNotFoundError) and not _drive_away(path):
                continue
            faults.report(e)
            failed[path] = saved
    sent_f, sent_before = data_dir / "sent-serato.json", m.get("sent_before") or {}
    ours = json.loads(sent_f.read_text()) if sent_f.exists() else {}
    for path in m["tags"].keys() - failed.keys():
        if path in sent_before:
            ours[path] = sent_before[path]
        else:
            ours.pop(path, None)
    _atomic(sent_f, json.dumps(ours).encode())
    return failed, restored
