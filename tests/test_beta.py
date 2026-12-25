"""Reports, and what the app's own server refuses.

Run: .venv/bin/python -m unittest tests.test_beta
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
TMP = tempfile.mkdtemp()
os.environ.setdefault("MD_DATA_DIR", TMP)
os.environ.setdefault("SETTINGS_FILE", str(Path(TMP) / "settings.json"))
os.environ.setdefault("DOWNLOAD_DIR", TMP)
import app  # noqa: E402
import beta  # noqa: E402


class Reports(unittest.TestCase):
    def test_nothing_asks_for_a_code_and_an_old_one_is_left_alone(self):
        old = app.DATA_DIR / "beta.json"
        old.write_text('{"code": "ABCDE12345", "machine": "another-mac"}')      # from a copy that needed one
        self.addCleanup(old.unlink)
        c = app.app.test_client()
        with mock.patch.dict(os.environ, {"C9_BETA_GATE": "1"}):
            self.assertEqual(c.get("/api/status").status_code, 200)
        sent = []
        with mock.patch.object(beta, "_post", lambda path, body: sent.append((path, body)) or {"ok": True}):
            self.assertEqual(c.post("/api/feedback", json={"kind": "bug", "text": "it broke", "include_log": False}).status_code, 200)
        self.assertEqual(set(sent[0][1]), {"kind", "version", "macos", "body"})   # no code, no ID of this Mac
        self.assertEqual(sent[0][1]["body"], {"text": "it broke", "contact": ""})
        self.assertIn("ABCDE12345", old.read_text())


class Hardening(unittest.TestCase):
    def test_no_sniffing_and_a_size_cap_on_dropped_files(self):
        c = app.app.test_client()
        h = c.get("/api/settings").headers
        self.assertEqual(h.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(h.get("Cache-Control"), "no-store")
        self.assertEqual(h.get("Referrer-Policy"), "no-referrer")
        for d in ("script-src 'self'", "object-src 'none'", "base-uri 'none'", "frame-ancestors 'none'"):
            self.assertIn(d, h.get("Content-Security-Policy"))
        self.assertEqual(h.get("Cross-Origin-Opener-Policy"), "same-origin")
        self.assertEqual(h.get("Cross-Origin-Resource-Policy"), "same-origin")
        self.assertIn("report-uri /api/csp-report", h.get("Content-Security-Policy"))
        self.assertEqual(c.head("/api/settings").status_code, 405, "methods the app never uses")
        self.assertEqual(c.options("/api/settings").status_code, 405)
        self.assertEqual(c.get("/api/settings", headers={"Sec-Fetch-Site": "cross-site"}).status_code, 403,
                         "nothing can be embedded by another site")
        self.assertEqual(c.get("/static/app.js").status_code, 200)
        self.assertEqual(c.get("/static/fonts/LilitaOne-OFL.txt").status_code, 404, "only HTML, scripts and the font")
        self.assertEqual(c.post("/api/csp-report", data=b'{"csp-report":{}}',
                                content_type="application/csp-report").status_code, 204)
        with mock.patch.dict(app.app.config, {"MAX_CONTENT_LENGTH": 10}):
            self.assertEqual(c.post("/api/media/upload", data=b"x" * 100,
                                    content_type="application/octet-stream").status_code, 413)


class ReportLog(unittest.TestCase):
    def test_attached_log_hides_the_username(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "app.log").write_text(f"error reading {Path.home()}/Music/a.mp3\n")
            self.assertEqual(beta.log_tail(Path(d)), "error reading /…")   # nor the folder or the song (test_safety.py has the rest)


if __name__ == "__main__":
    unittest.main()
