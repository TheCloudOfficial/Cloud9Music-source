"""What a failed song says: one plain sentence with what to do next, never the site's or the Mac's raw text.

Run: .venv/bin/python -m unittest tests.test_messages
"""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="c9-messages-"))
os.environ.update(SETTINGS_FILE=str(TMP / "settings.json"), DOWNLOAD_DIR=str(TMP / "dl"), MD_DATA_DIR=str(TMP), C9_SERVICE="")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app  # noqa: E402,F401  (gives downloader its folders)
import downloader  # noqa: E402
import faults  # noqa: E402
from yt_dlp.utils import DownloadError  # noqa: E402

SAYS = {
    "ERROR: [youtube] aaa: Unable to download API page: HTTPSConnection(host='www.youtube.com', port=443): Failed to "
    "resolve 'www.youtube.com' ([Errno 8] nodename nor servname provided, or not known)": "No internet connection. Check it, then Retry.",
    "[Errno 28] No space left on device": "The disk is full. Free up some space, then Retry.",
    "[Errno 1] Operation not permitted: '/x'": "macOS isn't letting Cloud9Music use this folder. Allow it in System "
                                               "Settings › Privacy & Security › Files & Folders, then Retry.",
    "ERROR: [youtube] aaa: Video unavailable": "Unavailable: it was deleted, made private, or the link is wrong.",
    "ERROR: unable to download video data: HTTP Error 403: Forbidden":
        "The site refused this download. Click Update downloader, then Retry.",
    "ERROR: Unsupported URL: https://example.com/a": "That link isn't supported. Paste a link to a song, playlist, set or album.",
}


class Messages(unittest.TestCase):
    def test_each_failure_has_its_sentence(self):
        for raw, said in SAYS.items():
            with self.subTest(raw[:50]):
                self.assertEqual(downloader.friendly_error(raw), said)


    def test_stems_and_cloud_catch_say_the_same_with_their_own_button(self):
        site = lambda s: DownloadError("ERROR: " + s)   # noqa: E731
        for e, said in ((site("Failed to resolve 'www.youtube.com'"), "No internet connection. Check it, then try again."),
                        (RuntimeError("Couldn't save a stem: No space left on device"),
                         "The disk is full. Free up some space, then try again."),
                        (site("HTTP Error 429: Too Many Requests"),
                         "The site is limiting requests right now. Try again in a few minutes."),
                        (RuntimeError("file:/a/404 Signature.mp3: Invalid data"), "file:/a/404 Signature.mp3: Invalid data")):
            with self.subTest(said), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(faults.in_tab(e), said)
        for f in ("stems.py", "setid.py"):
            code = Path(faults.__file__).with_name(f).read_text()
            self.assertIn("faults.in_tab(e)", code)
            self.assertNotIn("faults.report(e)", code)

    def test_retry_reads_a_link_again_that_could_not_be_read(self):
        failed = {"id": "j1", "url": "https://example.com/a", "title": "a", "kind": None, "status": "error",
                  "error": "No internet connection.", "tracks": [], "format": "mp3", "created": 0}
        page = app.app.test_client()
        for call in ("/api/retry/j1", "/api/retry-all"):
            with self.subTest(call), mock.patch.object(downloader, "resolve_job") as read, \
                    mock.patch.dict(downloader.jobs, {"j1": dict(failed)}, clear=True):
                self.assertEqual(page.post(call, json={}, headers={"Origin": "http://localhost"}).status_code, 200)
                self.assertEqual((downloader.jobs["j1"]["status"], downloader.jobs["j1"]["error"]), ("resolving", None))
                read.assert_called_once_with("j1", "https://example.com/a", "mp3")


if __name__ == "__main__":
    unittest.main()
