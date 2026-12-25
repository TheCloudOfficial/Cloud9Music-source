"""Keeps yt-dlp current inside the standalone app.

The app ships with a copy of yt-dlp, but YouTube/SoundCloud change often, so on
launch it checks PyPI (the official Python package index) for a newer release.
New versions are downloaded as wheels, checked against PyPI's SHA-256, unpacked to
~/Library/Application Support/Cloud9Music/yt-dlp/<version>/ and used from the
next launch on. Nothing inside the .app bundle is modified.
"""
import compileall
import hashlib
import io
import json
import re
import shutil
import sys
import threading
import urllib.request
import zipfile
from pathlib import Path

PYPI = "https://pypi.org/pypi/{name}/{ver}json"
UA = {"User-Agent": "Cloud9Music/1.0 (updater)"}

state = {"checking": False, "latest": None, "installed": None, "error": None}


def _get(url: str, timeout: float = 30) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _vtuple(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v or "0"))


def active_dir(base: Path) -> Path | None:
    """The newest downloaded yt-dlp, if any (recorded in current.txt)."""
    marker = base / "current.txt"
    try:
        d = base / marker.read_text().strip()
        return d if (d / "yt_dlp" / "__init__.py").exists() else None
    except OSError:
        return None


def activate(base: Path, bundled_dir: Path) -> None:
    """Put the newest yt-dlp first on sys.path (call before importing yt_dlp)."""
    d = active_dir(base)
    paths = [str(d)] if d else []
    paths.append(str(bundled_dir))
    for p in reversed(paths):
        if p not in sys.path:
            sys.path.insert(0, p)


def _wheel(name: str, version: str | None = None) -> tuple[str, bytes, dict]:
    meta = json.loads(_get(PYPI.format(name=name, ver=f"{version}/" if version else "")))
    files = [u for u in meta["urls"] if u["packagetype"] == "bdist_wheel" and u["filename"].endswith("py3-none-any.whl")]
    if not files:
        raise RuntimeError(f"No universal wheel for {name}")
    f = files[0]
    data = _get(f["url"], timeout=120)
    if hashlib.sha256(data).hexdigest() != f["digests"]["sha256"]:
        raise RuntimeError(f"Checksum mismatch for {f['filename']}")
    return meta["info"]["version"], data, meta


def update(base: Path, running_version: str) -> dict:
    """Download the latest yt-dlp (+ its matching yt-dlp-ejs) if newer than what's running."""
    state.update(checking=True, error=None)
    try:
        meta = json.loads(_get(PYPI.format(name="yt-dlp", ver="")))
        latest = meta["info"]["version"]
        state["latest"] = latest
        current = active_dir(base)
        have = current.name if current else running_version
        if _vtuple(latest) <= _vtuple(have):
            state["installed"] = have
        else:
            _install(base, latest)
    except Exception as e:  # noqa: BLE001 - offline, PyPI down... try again next launch
        state["error"] = str(e)[:300]
    finally:
        state["checking"] = False
    return dict(state)


def _install(base: Path, latest: str) -> None:
    """Download yt-dlp `latest` + its pinned yt-dlp-ejs, verify, unpack, and mark it current."""
    ver, ytdlp_whl, ytmeta = _wheel("yt-dlp", latest)
    pin = next((re.search(r"==\s*([\w.]+)", r).group(1) for r in ytmeta["info"].get("requires_dist") or []
                if r.startswith("yt-dlp-ejs") and "==" in r), None)
    _, ejs_whl, _ = _wheel("yt-dlp-ejs", pin)
    target = base / ver
    tmp = base / f".{ver}.tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    for whl in (ytdlp_whl, ejs_whl):
        with zipfile.ZipFile(io.BytesIO(whl)) as z:
            z.extractall(tmp)
    compileall.compile_dir(str(tmp), quiet=1)  # faster imports; this folder is writable
    shutil.rmtree(target, ignore_errors=True)
    tmp.rename(target)
    (base / "current.txt").write_text(ver)
    # keep only the newest two downloaded versions
    versions = sorted((p for p in base.iterdir() if p.is_dir() and not p.name.startswith(".")),
                      key=lambda p: _vtuple(p.name))
    for old in versions[:-2]:
        shutil.rmtree(old, ignore_errors=True)
    state["installed"] = ver


def update_in_background(base: Path, running_version: str) -> None:
    threading.Thread(target=update, args=(base, running_version), daemon=True).start()
