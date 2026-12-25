"""History by date for the Download, Set builder, Stems and Cloud Catch parts of the app (not Analyze).

Downloads and built sets are recorded here as they happen (history.db in the app's data folder); days from
before history was recorded are filled in once: downloads from your analyzed download files (the day each was
analyzed, right after it downloaded) and sets from the playlists saved in Cloud9Music/Sets.
Stems and Cloud Catch keep their own lists (stems.json, setid.json); "Remove from list" there only hides an
entry, so History still shows it.

The page asks for a month (which days have something) and then a day (what was done that day).
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import threading
import time
from pathlib import Path

from flask import Blueprint, jsonify, request

bp = Blueprint("history", __name__)
CTX: dict = {}
KINDS = ("downloads", "sets", "stems", "catch")


def init(app, *, data_dir: Path, download_dir: Path, store, stems_jobs, catch_jobs) -> None:
    """`stems_jobs()` / `catch_jobs()` return those tabs' saved jobs (every one, hidden ones too)."""
    CTX.update(db=data_dir / "history.db", download_dir=download_dir, sets_dir=download_dir / "Sets", store=store,
               stems=stems_jobs, catch=catch_jobs, lock=threading.Lock())
    with _db() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS events (key TEXT PRIMARY KEY, kind TEXT, ts REAL, day TEXT,
                      title TEXT, subtitle TEXT, data TEXT)""")
        db.execute("CREATE INDEX IF NOT EXISTS events_kind_day ON events(kind, day)")
        db.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT)")
    threading.Thread(target=_backfill, daemon=True).start()
    app.register_blueprint(bp)


def _db():
    db = sqlite3.connect(CTX["db"], timeout=30)
    db.row_factory = sqlite3.Row
    return db


def _day(ts: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(ts))


def _put(key: str, kind: str, ts: float, title: str, subtitle: str, data: dict, keep_time: bool = False) -> None:
    with CTX["lock"], _db() as db:
        if keep_time:                      # a retried download keeps the day it was first added
            r = db.execute("SELECT ts FROM events WHERE key=?", (key,)).fetchone()
            ts = r["ts"] if r else ts
        db.execute("INSERT OR REPLACE INTO events VALUES (?,?,?,?,?,?,?)",
                   (key, kind, ts, _day(ts), title, subtitle, json.dumps(data)))


# ------------------------------------------------------------------ recording
def record_download(t: dict, job: dict) -> None:
    """A download reached its end (done, already there, failed or locked)."""
    if t.get("status") not in ("done", "skipped", "error", "locked"):
        return
    data = {k: t.get(k) for k in ("status", "url", "page_url", "file", "error", "source_tier", "source_codec",
                                  "source_kbps", "artist", "duration", "note")}
    data["via"] = (t.get("via") or {}).get("url")
    data["playlist"] = job.get("title") if job.get("kind") == "playlist" else None
    data["format"] = job.get("format")
    _put("dl:" + t["id"], "downloads", t.get("created") or job.get("created") or time.time(), t.get("title") or "",
         t.get("artist") or "", data, keep_time=True)


def record_set(result: dict, request_: dict) -> str:
    """A set was built: kept with its tracks, so it can be looked at again."""
    keep = ("title", "artist", "bpm", "camelot", "key", "energy", "genre", "duration", "path", "found_path", "origin")
    tracks = [{k: t.get(k) for k in keep} for t in result.get("tracks") or []]
    ts = time.time()
    key = f"set:{int(ts * 1000)}"
    genres = result.get("genres") or (result.get("spec") or {}).get("genres") or request_.get("genres") or []
    label = result.get("label") or (result.get("spec") or {}).get("label") or "Set"
    minutes = result.get("minutes") or (result.get("spec") or {}).get("minutes") or request_.get("minutes")
    _put(key, "sets", ts, label + (" · " + ", ".join(genres) if genres else ""),
         f"{len(tracks)} tracks" + (f" · {minutes} min" if minutes else ""),
         {"tracks": tracks, "desc": request_.get("text") or request_.get("desc"), "exported": None})
    return key


def record_export(key: str | None, files: dict) -> None:
    """The set was saved as a playlist: remember where."""
    if not key:
        return
    with CTX["lock"], _db() as db:
        r = db.execute("SELECT data FROM events WHERE key=?", (key,)).fetchone()
        if r:
            d = json.loads(r["data"])
            d["exported"] = files
            db.execute("UPDATE events SET data=? WHERE key=?", (json.dumps(d), key))


def move_folder(old: str, new: str) -> None:
    """A download folder was renamed: point the downloads recorded in it at their new place."""
    o, n = json.dumps(old.rstrip("/") + "/")[1:-1], json.dumps(new.rstrip("/") + "/")[1:-1]   # as stored in data
    with CTX["lock"], _db() as db:
        db.execute("UPDATE events SET data = replace(data, ?, ?) WHERE kind='downloads' AND instr(data, ?) > 0",
                   (o, n, o))


# ------------------------------------------------------------------ filling in earlier days (once)
STAMP = re.compile(r"\((\d{4}-\d{2}-\d{2}) (\d{2})\.(\d{2})\)\.m3u8$")


def _replaced(p: str) -> bool:
    """A file that's gone because the same song is there in another format (e.g. .m4a now .mp3)."""
    from analysis import AUDIO_EXTS
    stem = os.path.splitext(p)[0]
    return not os.path.isfile(p) and any(os.path.isfile(stem + e) for e in AUDIO_EXTS)


def _backfill() -> None:
    try:
        with _db() as db:                     # earlier fill-ins listed both copies of a replaced file: drop the old one
            gone = [r["key"] for r in db.execute("SELECT key, json_extract(data,'$.file') f FROM events "
                                                 "WHERE key LIKE 'old:%'") if r["f"] and _replaced(r["f"])]
            db.executemany("DELETE FROM events WHERE key=?", [(k,) for k in gone])
            if db.execute("SELECT v FROM meta WHERE k='backfilled'").fetchone():
                return
        root = str(CTX["download_dir"]).rstrip("/") + "/"
        skip = (root + "Stems/", root + "Sets/", root + "Beat grids/")
        with CTX["store"]._db() as sdb:
            rows = sdb.execute("SELECT path, title, artist, duration, analyzed_at, mtime FROM tracks").fetchall()
        for r in rows:
            p = r["path"]
            if not p.startswith(root) or p.startswith(skip) or _replaced(p):
                continue
            # The dated folder it was downloaded into says the day; otherwise the day it was analyzed.
            top = p[len(root):].split("/", 1)[0]
            m = re.match(r"(\d{4}-\d{2}-\d{2})", top)
            ts = time.mktime(time.strptime(m.group(1) + " 12:00", "%Y-%m-%d %H:%M")) if m \
                else (r["analyzed_at"] or r["mtime"] or time.time())
            with _db() as db:
                if db.execute("SELECT 1 FROM events WHERE kind='downloads' AND json_extract(data,'$.file')=?",
                              (p,)).fetchone():
                    continue
            _put("old:" + p, "downloads", ts, r["title"] or Path(p).stem, r["artist"] or "",
                 {"status": "done", "file": p, "duration": r["duration"], "earlier": True, "no_time": True})
        sets = CTX["sets_dir"]
        if sets.is_dir():
            for f in sets.glob("*.m3u8"):
                m = STAMP.search(f.name)
                ts = time.mktime(time.strptime(f"{m.group(1)} {m.group(2)}:{m.group(3)}", "%Y-%m-%d %H:%M")) if m \
                    else f.stat().st_mtime
                tracks = []
                for line in f.read_text(encoding="utf-8", errors="ignore").splitlines():
                    if line.startswith("#EXTINF"):
                        name = line.split(",", 1)[-1]
                        a, t = (name.split(" - ", 1) + [""])[:2] if " - " in name else ("", name)
                        tracks.append({"artist": a, "title": t or name})
                    elif line and not line.startswith("#") and tracks:
                        tracks[-1]["path"] = line
                label = STAMP.sub("", f.name).removesuffix(".m3u8").removeprefix("Cloud9 · ").strip()
                _put("setfile:" + f.name, "sets", ts, label, f"{len(tracks)} tracks · saved playlist",
                     {"tracks": tracks, "exported": {"m3u8": str(f)}, "earlier": True, "no_time": not m})
        with _db() as db:
            db.execute("INSERT OR REPLACE INTO meta VALUES ('backfilled', ?)", (str(time.time()),))
    except Exception:  # noqa: BLE001 - history is a convenience; the next launch tries again
        pass


# ------------------------------------------------------------------ reading
def _jobs(kind: str) -> list[dict]:
    """Stems / Cloud Catch entries as history items."""
    out = []
    for j in (CTX["stems"] if kind == "stems" else CTX["catch"])():
        ts = j.get("created") or 0
        if kind == "stems":
            out.append({"key": j["id"], "ts": ts, "title": j.get("title") or "Song", "subtitle": j.get("artist") or "",
                        "data": {"status": j.get("status"), "mode": j.get("mode"), "format": j.get("format"),
                                 "out_dir": j.get("out_dir"), "stems": list((j.get("stems") or {}).keys()),
                                 "hidden": bool(j.get("hidden")), "error": j.get("error"),
                                 "exists": bool(j.get("out_dir")) and os.path.isdir(j.get("out_dir") or "")}})
        else:
            es = [e for e in j.get("entries") or [] if not e.get("id_gap")]
            out.append({"key": j["id"], "ts": ts, "title": j.get("title") or "Set", "subtitle": j.get("artist") or "",
                        "data": {"status": j.get("status"), "songs": len(es),
                                 "have": sum(1 for e in es if e.get("have_exact")), "hidden": bool(j.get("hidden")),
                                 "page_url": j.get("page_url"), "error": j.get("error"),
                                 "top": [f"{e['artist']} - {e['title']}" for e in es[:6]]}})
    return out


def month(kind: str, ym: str) -> dict:
    if kind in ("stems", "catch"):
        days: dict[str, int] = {}
        for it in _jobs(kind):
            d = _day(it["ts"])
            if d.startswith(ym):
                days[d] = days.get(d, 0) + 1
        return days
    with _db() as db:
        return {r["day"]: r["n"] for r in db.execute(
            "SELECT day, count(*) n FROM events WHERE kind=? AND day LIKE ? GROUP BY day", (kind, ym + "%"))}


def day(kind: str, d: str) -> list[dict]:
    if kind in ("stems", "catch"):
        items = [it for it in _jobs(kind) if _day(it["ts"]) == d]
    else:
        with _db() as db:
            items = [dict(r) | {"data": json.loads(r["data"])} for r in db.execute(
                "SELECT key, ts, title, subtitle, data FROM events WHERE kind=? AND day=? ORDER BY ts DESC", (kind, d))]
    for it in items:
        f = it["data"].get("file")
        if f:
            it["data"]["exists"] = os.path.isfile(f)
    return sorted(items, key=lambda x: -x["ts"])


def latest(kind: str) -> str | None:
    """The most recent day with something, so the calendar can open there."""
    if kind in ("stems", "catch"):
        ts = max((it["ts"] for it in _jobs(kind)), default=None)
        return _day(ts) if ts else None
    with _db() as db:
        r = db.execute("SELECT max(day) d FROM events WHERE kind=?", (kind,)).fetchone()
        return r["d"] if r else None


@bp.get("/api/history/<kind>/month")
def api_month(kind):
    if kind not in KINDS:
        return jsonify(error="That list isn't available."), 404
    ym = request.args.get("m") or time.strftime("%Y-%m")
    if not re.fullmatch(r"\d{4}-\d{2}", ym):
        return jsonify(error="That month couldn't be opened. Pick another."), 400
    return jsonify(days=month(kind, ym), latest=latest(kind))


@bp.get("/api/history/<kind>/day")
def api_day(kind):
    d = request.args.get("d") or ""
    if kind not in KINDS or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
        return jsonify(error="That day couldn't be opened. Pick another."), 400
    return jsonify(items=day(kind, d))


@bp.post("/api/history/reveal")
def api_reveal():
    """Show a file or folder from history in Finder (only paths history itself recorded)."""
    path = (request.get_json(silent=True) or {}).get("path") or ""
    stem_dir = (bool(path) and any(j.get("out_dir") == path for j in CTX["stems"]())
                and Path(path).resolve().parent == (CTX["download_dir"] / "Stems").resolve())
    known = stem_dir
    if not known:
        with _db() as db:   # the whole quoted JSON string, so a longer recorded value can't vouch for part of it
            known = bool(db.execute("SELECT 1 FROM events WHERE instr(data, ?) > 0 LIMIT 1",
                                    (json.dumps(path),)).fetchone())
    if not known or not os.path.exists(path):
        return jsonify(error="That file isn't there any more (moved, renamed, or its drive was unplugged)."), 404
    # Only a stems folder is opened; anything else is shown in Finder, so an .app bundle is never launched.
    subprocess.run(["open", path] if stem_dir and os.path.isdir(path) else ["open", "-R", path])
    return jsonify(ok=True)
