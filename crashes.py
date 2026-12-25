"""Crash reports the person can choose to send. Nothing here sends anything: the page shows the report and asks.

While the app runs, Python's own faulthandler writes to crash.log if the app is about to die (a fault in native code,
or an error that ends it). Quitting, force-quitting and a power cut leave it empty. The next start turns a crash.log
with something in it into crash-report.txt, cleaned like a bug report's log, which stays until they answer.
"""
from __future__ import annotations

import faulthandler
import time
import traceback
from pathlib import Path

import beta

_live = None      # kept open while the app runs: a crash is no time to open files


def pending(data_dir: Path) -> bool:
    """The last run crashed and its report isn't made yet (so app.log is still needed)."""
    live = data_dir / "crash.log"
    return live.exists() and live.stat().st_size > 0


def start(data_dir: Path) -> None:
    """Make the last run's report if it crashed, then watch this run. A problem here never stops the app opening."""
    try:
        _start(data_dir)
    except Exception as e:  # noqa: BLE001 - a full disk, a crash.log that can't be read…
        print("crash reports are off this time:", type(e).__name__, e)


def _start(data_dir: Path) -> None:
    global _live
    live = data_dir / "crash.log"
    if pending(data_dir):
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(live.stat().st_mtime))
        first, *threads = live.read_text(errors="replace").split("\n\n")
        threads.sort(key=lambda t: not t.startswith("Current thread"))      # the one that crashed comes last in the file
        what = beta.clean("\n\n".join([first, *threads]).splitlines()[:300])
        (data_dir / "crash-report.txt").write_text(
            f"Crash report: Cloud9Music closed unexpectedly, {when}\n\n{what}\n\nBefore that, in the app's log:\n{beta.log_tail(data_dir, 60)}\n")
    _live = open(live, "w")
    faulthandler.enable(_live)


def record() -> None:
    """An error is about to end the app: keep it for the next start."""
    if _live:
        traceback.print_exc(file=_live)
        _live.flush()


def report(data_dir: Path) -> str:
    try:
        return (data_dir / "crash-report.txt").read_text()
    except OSError:
        return ""


def clear(data_dir: Path) -> None:
    (data_dir / "crash-report.txt").unlink(missing_ok=True)
