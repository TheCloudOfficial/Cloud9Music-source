"""Crash reports (asked for, shown, sent only on a click) and the notice of a newer version.

Run: .venv/bin/python -m unittest tests.test_crash_update
"""
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp()).resolve()
os.environ.update(MD_DATA_DIR=str(TMP / "data"), DOWNLOAD_DIR=str(TMP / "music"),
                  SETTINGS_FILE=str(TMP / "settings.json"), C9_SERVICE="", MD_BIN_DIR=str(ROOT / ".venv" / "bin"))
(TMP / "data").mkdir()
import app  # noqa: E402
import appupdate  # noqa: E402
import beta  # noqa: E402
import crashes  # noqa: E402

DATA = TMP / "data"


def run(end: str) -> None:
    """One run of the app, in a process of its own, that ends with this line."""
    subprocess.run([sys.executable, "-c", f"import crashes, os, sys, signal; from pathlib import Path\n"
                    f"crashes.start(Path({str(DATA)!r}))\n{end}"], cwd=ROOT, capture_output=True)


class Crashes(unittest.TestCase):
    def setUp(self):
        for f in ("crash.log", "crash-report.txt", "app.log"):
            (DATA / f).unlink(missing_ok=True)
        self.c = app.app.test_client()
        p = mock.patch.object(beta, "SERVICE", "https://service.test")
        p.start()
        self.addCleanup(p.stop)

    def test_quitting_or_being_stopped_is_not_a_crash(self):
        for end in ("os._exit(0)", "os.kill(os.getpid(), signal.SIGKILL)", "os.kill(os.getpid(), signal.SIGTERM)"):
            run(end)
            self.assertFalse(crashes.pending(DATA), end)

    def test_a_crash_is_shown_cleaned_and_sent_only_on_a_click(self):
        (DATA / "app.log").write_text(f"error reading {Path.home()}/Music/My Secret Song.mp3\n")
        run("os.abort()")
        self.assertTrue(crashes.pending(DATA))
        run("os._exit(0)")                                   # the next start makes the report, and keeps it
        run("os._exit(0)")
        with mock.patch.object(beta, "_post") as post:
            text = self.c.get("/api/crash").get_json()["text"]
            self.assertIn("Fatal Python error: Aborted", text)
            self.assertNotIn("Secret", text)
            self.assertNotIn(str(Path.home()), text)
            post.assert_not_called()                         # looking sends nothing
            post.side_effect = ValueError("offline")
            self.assertEqual(self.c.post("/api/crash", json={"send": True}).status_code, 502)
            self.assertEqual(self.c.get("/api/crash").get_json()["text"], text)     # still there to try again
            post.side_effect = None
            self.assertEqual(self.c.post("/api/crash", json={"send": True}).status_code, 200)
            self.assertEqual(post.call_args.args[1]["body"], {"text": text})        # exactly what was shown
            self.assertEqual(self.c.get("/api/crash").get_json()["text"], "")

    def test_dont_send_throws_it_away(self):
        (DATA / "crash-report.txt").write_text("x")
        with mock.patch.object(beta, "_post") as post:
            self.c.post("/api/crash", json={"send": False})
            post.assert_not_called()
        self.assertFalse((DATA / "crash-report.txt").exists())

    def test_the_thread_that_crashed_is_never_cut_off(self):
        other = "Thread 0x1 (most recent call first):\n" + '  File "/a/b.py", line 1 in wait\n' * 5
        (DATA / "crash.log").write_text("Fatal Python error: Aborted\n\n" + "\n".join([other] * 200)
                                        + '\nCurrent thread 0x2 (most recent call first):\n  File "/a/culprit.py", line 9 in boom\n')
        run("os._exit(0)")
        self.assertIn("File culprit.py, line 9 in boom", crashes.report(DATA))

    def test_a_damaged_crash_log_never_stops_the_app_opening(self):
        (DATA / "crash.log").mkdir()
        self.addCleanup((DATA / "crash.log").rmdir)
        (DATA / "crash.log" / "x").touch()
        self.addCleanup((DATA / "crash.log" / "x").unlink)
        with mock.patch("builtins.print") as said:
            crashes.start(DATA)
        self.assertIn("crash reports are off", said.call_args.args[0])

    def test_an_error_that_ends_the_app_counts(self):
        run("try: 1/0\nexcept Exception: crashes.record(); raise")
        run("os._exit(0)")
        self.assertIn("ZeroDivisionError", crashes.report(DATA))


class Newer(unittest.TestCase):
    def setUp(self):
        (DATA / "newest.json").unlink(missing_ok=True)

    def ask(self, tag, now=False, current="1.0.9"):
        with mock.patch.object(appupdate, "REPO", "someone/app"), mock.patch.object(appupdate, "APP_VERSION", current), \
                mock.patch.object(appupdate.updater, "_get", side_effect=tag if isinstance(tag, Exception) else None,
                                  return_value=b'{"tag_name": "%s", "html_url": "https://bad.test"}' % str(tag).encode()) as get:
            return appupdate.check(DATA, now), get.call_count

    def test_off_until_there_is_a_page_to_ask(self):
        with mock.patch.object(appupdate, "REPO", ""), mock.patch.object(appupdate.updater, "_get") as get:
            self.assertFalse(appupdate.check(DATA, True)["on"])
            get.assert_not_called()

    def test_the_page_it_asks_is_the_one_acknowledgements_links_to(self):
        self.assertIn(f'href="https://github.com/{appupdate.REPO}"', (ROOT / "static/credits.html").read_text())

    def test_newer_as_numbers_and_only_our_own_address(self):
        r, _ = self.ask("v1.0.10")
        self.assertEqual((r["newer"], r["url"]), ("1.0.10", "https://cloud9tool.com/cloud9music/"))
        for tag in ("1.0.9", "v1.0.8", "0.9"):
            self.assertIsNone(self.ask(tag, now=True)[0]["newer"], tag)

    def test_once_a_day_unless_asked(self):
        self.assertEqual(self.ask("1.1")[1], 1)
        r, asked = self.ask("1.2")
        self.assertEqual((r["newer"], asked), ("1.1", 0))
        self.assertEqual(self.ask("1.2", now=True)[0]["newer"], "1.2")
        with mock.patch.object(time, "time", return_value=time.time() + 90000):
            self.assertEqual(self.ask("1.3")[1], 1)

    def test_a_page_without_a_release_yet_is_not_an_error(self):
        r, _ = self.ask(urllib.error.HTTPError("https://api.github.com", 404, "Not Found", None, None), now=True)
        self.assertEqual((r["newer"], r.get("error"), r["checked"]), (None, None, True))
        self.assertIn("error", self.ask(urllib.error.HTTPError("https://api.github.com", 403, "Limited", None, None), now=True)[0])

    def test_a_failed_or_odd_answer_is_only_an_error(self):
        for bad in (OSError("offline"), "<b>1.1</b>", "nightly"):
            r, _ = self.ask(bad, now=True)
            self.assertIsNone(r["newer"])
            self.assertIn("Couldn't check", r["error"])


class Pages(unittest.TestCase):
    def test_privacy_names_everyone_the_app_talks_to(self):
        page = (ROOT / "static" / "privacy.html").read_text(encoding="utf-8")
        said = {"itunes.apple.com": "iTunes", "api.deezer.com": "Deezer", "musicbrainz.org": "MusicBrainz", "pypi.org": "PyPI",
                "open.spotify.com": "Spotify", "music.apple.com": "Apple Music", "api.github.com": "GitHub",
                "api.cloud9musicbeta.com": "our service", "www.youtube.com": "YouTube", "github.com": "GitHub"}
        shops = {"www.traxsource.com", "www.qobuz.com", "www.junodownload.com", "www.djcity.com", "www.beatport.com", "www.amazon.com",
                 "us.7digital.com", "bandcamp.com", "app.bpmsupreme.com", "cloud9tool.com"}      # only links that open in the browser
        for f in ROOT.glob("*.py"):
            if f.name.startswith("make_"):
                continue
            for host in re.findall(r"https://([a-z0-9.-]+\.[a-z]+)", f.read_text(encoding="utf-8")):
                if host not in shops:
                    self.assertIn(said.get(host, f"{host} (in {f.name}) isn't in the privacy page"), page)

    def test_the_menu_pages_exist(self):
        c = app.app.test_client()
        for name in ("help", "news", "privacy", "credits", "licenses"):
            r = c.get(f"/static/{name}.html")
            self.assertEqual(r.status_code, 200, name)
            r.close()


if __name__ == "__main__":
    unittest.main()
