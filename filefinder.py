"""Finds where music files are now, when the library's recorded location no longer exists.

Builds an index of audio files on this Mac and any connected drives:
1. Spotlight (mdfind) - fast, covers everything Spotlight has indexed.
2. A direct walk of connected drives Spotlight returned nothing for (e.g. drives it doesn't index).
Missing tracks are matched by file name (accents compared the same however the drive stores them).
When several files share the name, the one closest in size to what rekordbox recorded wins (tag edits
change a file by a few bytes; a broken or different copy is far off), then the one whose folder
path matches the most.
"""
import os
import subprocess
import threading
import time
import unicodedata
from pathlib import Path

AUDIO_EXTS = {".mp3", ".m4a", ".aac", ".flac", ".wav", ".aif", ".aiff", ".alac", ".ogg", ".opus", ".mp4"}


def _name_key(name: str) -> str:
    """Same key for 'Café' whether the disk stores é as one character or as e + accent."""
    return unicodedata.normalize("NFC", name).casefold()


SKIP_DIRS = {".Spotlight-V100", ".Trashes", ".fseventsd", ".DocumentRevisions-V100", ".TemporaryItems",
             "System", "Library", "Applications", "PIONEER"}


class FileIndex:
    def __init__(self):
        self.by_name: dict[str, list[str]] = {}
        self.built_at = 0.0
        self.volumes: tuple = ()
        self.count = 0
        self.building = False
        self.lock = threading.Lock()

    @staticmethod
    def mounted_volumes() -> tuple:
        try:
            return tuple(sorted(v for v in os.listdir("/Volumes")
                                if not os.path.islink(f"/Volumes/{v}") and v != "Macintosh HD"))
        except OSError:
            return ()

    def stale(self, max_age: float = 1800) -> bool:
        return (time.time() - self.built_at > max_age) or self.volumes != self.mounted_volumes()

    def build(self) -> None:
        with self.lock:
            if self.building:
                return
            self.building = True
        try:
            paths: set[str] = set()
            try:
                out = subprocess.run(["mdfind", "-0", "kMDItemContentTypeTree == 'public.audio'"],
                                     capture_output=True, timeout=60).stdout
                paths.update(p for p in out.decode("utf-8", "ignore").split("\0") if p)
            except Exception:  # noqa: BLE001 - Spotlight off / timed out
                pass
            volumes = self.mounted_volumes()
            for vol in volumes:                     # drives Spotlight doesn't cover: walk them
                root = f"/Volumes/{vol}"
                if any(p.startswith(root + "/") for p in paths):
                    continue
                for dirpath, dirnames, filenames in os.walk(root):
                    dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
                    for f in filenames:
                        if os.path.splitext(f)[1].lower() in AUDIO_EXTS and not f.startswith("._"):
                            paths.add(os.path.join(dirpath, f))
            index: dict[str, list[str]] = {}
            for p in paths:
                if os.path.splitext(p)[1].lower() in AUDIO_EXTS:
                    index.setdefault(_name_key(os.path.basename(p)), []).append(p)
            self.by_name, self.count, self.volumes, self.built_at = index, len(paths), volumes, time.time()
        finally:
            self.building = False

    def locate(self, path: str, size: int | None = None) -> str | None:
        """Where a file recorded at `path` is now (None if not found)."""
        cands = self.by_name.get(_name_key(os.path.basename(path)))
        if not cands:
            return None
        want_dirs = [_name_key(d) for d in Path(path).parent.parts[::-1]]

        def score(c: str) -> tuple:
            try:
                have = os.path.getsize(c)
            except OSError:
                return (9, 0)
            if not size:
                tier = 1
            elif have == size:
                tier = 0
            elif abs(have - size) <= max(65536, size * 0.02):
                tier = 1                       # same recording, tags rewritten
            else:
                tier = 2                       # different or damaged copy
            same = 0
            for a, b in zip(want_dirs, [_name_key(d) for d in Path(c).parent.parts[::-1]]):
                if a != b:
                    break
                same += 1
            return (tier, -same)

        tier, same, best = min((*score(c), c) for c in cands)
        # A same-named file of a different size in an unrelated folder is likely another song
        # (e.g. "01 Intro.mp3"): don't claim it.
        return None if tier >= 2 and same == 0 else best


def _size(p: str) -> int | None:
    try:
        return os.stat(p).st_size
    except OSError:
        return None


def relocate(tracks: list[dict], index: FileIndex) -> dict:
    """Mark each track on_disk / found_path / incomplete. Returns counts.

    A file far smaller than the size rekordbox recorded is a cut-off copy (e.g. an interrupted
    transfer): it's flagged and not treated as usable.
    """
    found = incomplete = 0
    for t in tracks:
        t.pop("found_path", None)
        t.pop("incomplete", None)
        p = t.get("path")
        if not p or not p.startswith("/"):        # streaming entries (e.g. Apple Music), not files
            t["on_disk"] = False
            continue
        have = _size(p)
        if have is None:
            new = index.locate(p, t.get("size"))
            if new:
                t["found_path"], have = new, _size(new)
        want = t.get("size")
        if have is not None and want and have < want * 0.5:
            t["incomplete"] = True
            incomplete += 1
            have = None
        t["on_disk"] = have is not None
        found += bool(t["on_disk"] and t.get("found_path"))
    return {"on_disk": sum(1 for t in tracks if t["on_disk"]), "relocated": found, "incomplete": incomplete}
