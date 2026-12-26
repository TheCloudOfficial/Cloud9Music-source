"""Cloud Catch with no internet: it says so, keeps trying, and goes on when the connection is back.

Run: .venv/bin/python -m unittest tests.test_setid_offline
"""
import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TMP = Path(tempfile.mkdtemp(prefix="c9-offline-"))
os.environ.update(SETTINGS_FILE=str(TMP / "settings.json"), DOWNLOAD_DIR=str(TMP / "dl"), MD_DATA_DIR=str(TMP), C9_SERVICE="")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app  # noqa: E402,F401  (gives setid its folders)
import setid  # noqa: E402


class Offline(unittest.TestCase):
    def test_it_waits_for_the_connection_and_does_not_blame_a_limit(self):
        down = OSError("Cannot connect to host x:443 ssl:default [nodename nor servname provided, or not known]")
        said, job = [], {"id": "a", "status": "working"}
        keep = setid._set
        with mock.patch("shazamio.Shazam.recognize", mock.AsyncMock(side_effect=[down] * 30 + [{}] * 9)), \
                mock.patch.object(setid, "GATE", setid.Pacer(per_min=600000)), \
                mock.patch.object(setid.Pacer, "limited", side_effect=AssertionError("treated as a limit")), \
                mock.patch.object(setid, "_clip_wav", return_value=b"clip"), \
                mock.patch.object(setid, "_set", lambda j, **k: (said.append(k.get("stage")), keep(j, **k))):
            asyncio.run(setid._recognise(job, "song.wav", 30.0))
        self.assertIn("No internet connection. Listening continues on its own once it's back.", said)
        self.assertFalse([s for s in said if s and "slow down" in s])
        self.assertTrue(job["windows"])


if __name__ == "__main__":
    unittest.main()
