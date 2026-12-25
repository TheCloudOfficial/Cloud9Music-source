"""Back up and restore what the app knows: grids, hot cues, song analysis, history, the Stems and Cloud Catch lists and
the settings. One .zip, saved where the person chooses.

Never in it, and never touched by a restore: music files, the rekordbox and Serato libraries, and the lists of what was
sent to them (those describe the libraries as they are now, so an old list would be wrong).

A restore happens at the next start, before anything has the files open (desktop.py calls apply()). What's there now is
moved to before-restore/, so it can be undone; an undo works the same way, so it can be undone too.
"""
from __future__ import annotations

import json
import re
import shutil
import sqlite3
import tempfile
import time
import zipfile
import zlib
from pathlib import Path

import updater

DBS = {"cloud9.db": "tracks", "grids.db": "edits", "history.db": "events"}      # file -> a table it must have
FILES = {"settings.json": dict, "setid.json": list, "stems.json": list}
NAMES = [*DBS, *FILES]
SIDE = ("-journal", "-wal", "-shm")                 # SQLite's own files next to a database
MAX = 8 * 1024 ** 3                                 # more than any real backup
INFO = "backup.json"
note = ""                                           # what apply() did, shown once by the page


class BackupError(Exception):
    """With a message for the person."""


def _path(name: str, data: Path, settings: Path) -> Path:
    return settings if name == "settings.json" else data / name


def make(dest: Path, data: Path, settings: Path, version: str) -> int:
    """Write the backup; returns its size. A backup that fails halfway never replaces a good one."""
    part = dest.with_name(dest.name + ".part")
    try:
        with tempfile.TemporaryDirectory(dir=data, prefix="backup-tmp-") as tmp:
            files = []
            with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
                for name in NAMES:
                    src = _path(name, data, settings)
                    if not src.is_file():
                        continue
                    if name in DBS:                 # SQLite's own copy: right even while the app writes to it
                        copy = Path(tmp) / name
                        a, b = sqlite3.connect(src, timeout=30), sqlite3.connect(copy)
                        try:
                            a.backup(b)
                        finally:
                            a.close(), b.close()
                        src = copy
                    z.write(src, name)
                    files.append(name)
                z.writestr(INFO, json.dumps({"app": "Cloud9Music", "version": version, "made": time.time(), "files": files}))
        part.replace(dest)
    except (OSError, sqlite3.Error) as e:
        part.unlink(missing_ok=True)
        print("backup failed:", type(e).__name__, e)
        raise BackupError("Couldn't save the backup there. Check that the disk has room and isn't read-only, or choose another folder.")
    return dest.stat().st_size


def _count(db: Path, table: str) -> int:
    """How many rows; ValueError if this isn't a sound database of ours. A backup can come from anywhere, so nothing in
    it that could run by itself (a trigger, a view) is taken."""
    c = sqlite3.connect(db)
    try:
        c.execute("PRAGMA trusted_schema=OFF")
        kinds = {(t, n) for t, n in c.execute("SELECT type, name FROM sqlite_master")}
        if {t for t, _ in kinds} - {"table", "index"} or ("table", table) not in kinds or c.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError(db.name)
        return c.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
    except sqlite3.Error as e:
        raise ValueError(db.name) from e
    finally:
        c.close()


def read(src: Path, data: Path, version: str) -> dict:
    """Unpack and check a backup, ready for confirm(). Returns what's in it."""
    shutil.rmtree(data / "restore-check", ignore_errors=True)
    into = data / "restore-check"
    try:
        with zipfile.ZipFile(src) as z:
            sizes = {i.filename: i.file_size for i in z.infolist()}
            if sizes.get(INFO, MAX) > 100_000:
                raise ValueError("no " + INFO)
            info = json.loads(z.read(INFO))
            files = info["files"]
            if info["app"] != "Cloud9Music" or not files or set(files) - set(NAMES) or set(sizes) != {*files, INFO} or len(z.infolist()) != len(sizes):
                raise ValueError("not our files")
            info["made"] = float(info["made"])
            time.localtime(info["made"])
            if updater._vtuple(str(info["version"])) > updater._vtuple(version):
                raise BackupError(f"This backup is from a newer Cloud9Music ({str(info['version'])[:20]}). Update the app, then restore it.")
            if sum(sizes.values()) > min(MAX, shutil.disk_usage(data).free):
                raise BackupError("There isn't enough room on this Mac to restore this backup.")
            into.mkdir()
            for name in files:
                with z.open(name) as a, open(into / name, "wb") as b:       # never more than the size it was checked for
                    shutil.copyfileobj(a, b)
        found = {n: _count(into / n, DBS[n]) for n in files if n in DBS}
        for n in files:
            if n in FILES:
                saved = json.loads((into / n).read_text())
                # A job's ID names a work folder the app deletes when it's done: only IDs the app itself could have made.
                if not isinstance(saved, FILES[n]) or FILES[n] is list and not all(
                        isinstance(j, dict) and re.fullmatch(r"[0-9a-f]{10}", str(j.get("id"))) for j in saved):
                    raise ValueError(n)
        (into / INFO).write_text(json.dumps(info))
    except BackupError:
        raise
    except (OSError, ValueError, KeyError, TypeError, OverflowError, RuntimeError, NotImplementedError, EOFError,
            zipfile.BadZipFile, zlib.error) as e:
        shutil.rmtree(into, ignore_errors=True)
        print("not a usable backup:", type(e).__name__, e)
        raise BackupError("That file isn't a Cloud9Music backup, or it's damaged. Choose another one.")
    return {"made": info["made"], "songs": found.get("cloud9.db", 0), "grids": found.get("grids.db", 0)}


def _info(folder: Path) -> dict | None:
    try:
        return json.loads((folder / INFO).read_text())
    except (OSError, ValueError):
        return None


def before(data: Path) -> float | None:
    """When the last restore was, if it can still be undone."""
    return (_info(data / "before-restore") or {}).get("restored")


def confirm(data: Path, undo: bool = False) -> None:
    """Use the backup read() checked, or go back to before the last restore, at the next start."""
    if _info(data / "restore-next"):                # it may hold the only copy of what was there before
        raise BackupError("A restore is already waiting. Quit Cloud9Music and open it again to finish that one first.")
    src = data / ("before-restore" if undo else "restore-check")
    if not _info(src):
        raise BackupError("There's nothing to restore. Choose a backup first.")
    if undo:
        for n in DBS:                               # finishes whatever a crash left half written
            if (src / n).is_file():
                sqlite3.connect(src / n).execute("SELECT count(*) FROM sqlite_master").connection.close()
    shutil.rmtree(data / "restore-next", ignore_errors=True)
    src.rename(data / "restore-next")


def apply(data: Path, settings: Path) -> None:
    """At the start, before anything opens the files. Every step is a move, and if it's cut short the next start carries
    on where it stopped. A problem here never stops the app opening."""
    global note
    shutil.rmtree(data / "restore-check", ignore_errors=True)
    for left in data.glob("backup-tmp-*"):
        shutil.rmtree(left, ignore_errors=True)
    new, old = data / "restore-next", data / "before-restore"
    if not (info := _info(new)):
        return
    try:
        if not (new / "started").exists():
            shutil.rmtree(old, ignore_errors=True)
            old.mkdir()
            (new / "started").touch()
        for name in NAMES:
            now = _path(name, data, settings)
            if name in info["files"] and not (new / name).exists():
                continue                            # already in place, from a start that was cut short
            for f in (now, *(now.with_name(now.name + s) for s in SIDE)):
                if f.exists() and not (old / f.name).exists():
                    f.replace(old / f.name)
            if name in info["files"]:
                (new / name).replace(now)
        kept = [n for n in NAMES if (old / n).exists()]
        (old / INFO).write_text(json.dumps({"app": "Cloud9Music", "files": kept, "restored": time.time()}))
        (new / INFO).unlink()                       # done: from here on the next start won't begin again
        shutil.rmtree(new, ignore_errors=True)
        note = ("Your backup is restored." if "made" in info else "Everything is back to how it was before the restore.") \
            + " To undo that, choose Restore from Backup in the File menu."
    except OSError as e:
        print("restore stopped:", type(e).__name__, e)
        note = "The restore isn't finished yet. Quit Cloud9Music and open it again to finish it."
