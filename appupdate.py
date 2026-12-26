"""Is there a newer Cloud9Music? Reads one version number from the app's public GitHub page, at most once a day.

Only ever a notice with a Download button: nothing is downloaded or installed. The button's address is written here,
never taken from the answer.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
from pathlib import Path

import updater
from version import APP_VERSION

REPO = "TheCloudOfficial/Cloud9Music-source"      # the public page. Empty: nothing is asked and the menu item is off
PAGE = "https://cloud9tool.com/cloud9music/"       # where the Download button goes
EVERY = 86400


def _newest() -> str:
    try:
        d = json.loads(updater._get(f"https://api.github.com/repos/{REPO}/releases/latest", timeout=10))
    except urllib.error.HTTPError as e:
        if e.code == 404:                      # the page is up, with no release on it yet
            return ""
        raise
    m = re.fullmatch(r"v?(\d+(?:\.\d+){1,3})", str(d.get("tag_name")))
    if not m:
        raise ValueError("no version in the answer")
    return m.group(1)


def check(data_dir: Path, now: bool = False) -> dict:
    """{current, on, newer: "1.1" or None, url}, plus error when it couldn't ask. now: they pressed Check for Updates."""
    out = {"current": APP_VERSION, "on": bool(REPO), "newer": None, "url": PAGE}
    if not REPO:
        return out
    kept = data_dir / "newest.json"
    try:
        last = json.loads(kept.read_text())
        at, version = float(last["at"]), str(last["version"])
    except (OSError, ValueError, KeyError, TypeError):
        at, version = 0.0, ""
    if now or not 0 <= time.time() - at < EVERY:
        try:
            version = _newest()
            out["checked"] = True
        except Exception as e:  # noqa: BLE001 - offline, no release yet, GitHub busy: ask again tomorrow
            print("update check:", type(e).__name__, e)
            out["error"] = "Couldn't check for a new version. Check your internet connection and try again."
        kept.write_text(json.dumps({"at": time.time(), "version": version}))
    if version and updater._vtuple(version) > updater._vtuple(APP_VERSION):
        out["newer"] = version
    return out
