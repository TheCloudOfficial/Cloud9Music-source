"""Fixes from the 2026-12-24 security review: tags are written every time, background faults are logged and
explained in plain words, odd requests are refused, and the downloader's updates are only installed when genuine.

Run: .venv/bin/python -m unittest tests.test_safety
"""
import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp()).resolve()
os.environ.update(MD_DATA_DIR=str(TMP / "data"), DOWNLOAD_DIR=str(TMP / "music"),
                  SETTINGS_FILE=str(TMP / "settings.json"), C9_SERVICE="", MD_BIN_DIR=str(ROOT / ".venv" / "bin"))
(TMP / "data").mkdir()
import app  # noqa: E402
import gridjobs  # noqa: E402
import lyrics  # noqa: E402
import setid  # noqa: E402
import stems  # noqa: E402
import updater  # noqa: E402
import analysis  # noqa: E402
import beta  # noqa: E402
import genresound  # noqa: E402
import mediain  # noqa: E402
import rbsend  # noqa: E402
from mutagen.easyid3 import EasyID3  # noqa: E402
from mutagen.id3 import ID3  # noqa: E402

PLAIN = "Something went wrong inside Cloud9Music"


def logged(fn):
    """Runs fn and returns what it wrote to app.log (stderr)."""
    out = io.StringIO()
    with contextlib.redirect_stderr(out):
        fn()
    return out.getvalue()


class EditedTags(unittest.TestCase):
    def song(self, name):
        p = app.DOWNLOAD_DIR / name
        subprocess.run([str(ROOT / ".venv/bin/ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "anullsrc", "-t", "1", str(p)],
                       check=True)
        tags = EasyID3()
        tags["genre"] = "Music"
        tags.save(p)
        st = p.stat()
        app.STORE.put({"path": str(p), "size": st.st_size, "mtime": st.st_mtime, "title": name, "artist": "A", "bpm": 127.0,
                       "key": "Am", "genre": "Dance", "genre_source": "itunes", "error": None, "analyzed_at": 0})
        return p

    def test_a_tag_you_just_edited_is_replaced_too(self):
        mine, other = self.song("mine.mp3"), self.song("other.mp3")
        tags = EasyID3(mine)
        tags["genre"], tags["bpm"] = "My Own Genre", "99"
        tags.save()
        r = app.app.test_client().post("/api/music/write-tags", json={"paths": [str(mine), str(other)]}).get_json()
        self.assertEqual((EasyID3(mine)["genre"], EasyID3(mine)["bpm"]), (["Dance"], ["127"]))
        self.assertEqual(EasyID3(other)["genre"], ["Dance"])
        self.assertEqual((r["written"], r["failed"]), (2, []))
        self.assertNotAlmostEqual(app.STORE.get(str(mine))["mtime"], mine.stat().st_mtime, places=3)   # still re-read later

    def write(self, *paths):
        return app.app.test_client().post("/api/music/write-tags", json={"paths": [str(p) for p in paths]}).get_json()

    def test_a_different_value_is_replaced_on_the_first_press(self):
        p = self.song("edited.mp3")
        tags = EasyID3(p)
        tags["bpm"], tags["genre"] = "99", "Afro House"
        tags.save()
        with mock.patch.object(app.ANALYZER, "_analyze", return_value={"bpm": 127.0, "key": "Am"}):
            app.ANALYZER._work(str(p))                      # opening Playlists reads the edited file again
        app.STORE.update(str(p), genre="Dance")
        self.assertEqual(self.write(p), {"written": 1, "failed": []})
        now = EasyID3(p)
        self.assertEqual((now["bpm"], now["genre"], ID3(p)["TKEY"].text), (["127"], ["Dance"], ["Am"]))

    def test_every_file_type_gets_ours_over_its_own(self):
        import mutagen
        for name, keys in (("a.m4a", ("tmpo", "----:com.apple.iTunes:initialkey", "\xa9gen")), ("a.flac", ("BPM", "INITIALKEY", "GENRE")),
                           ("a.wav", ("TBPM", "TKEY", "TCON")), ("a.aiff", ("TBPM", "TKEY", "TCON"))):
            p = self.song("base.mp3").with_name(name)
            subprocess.run([str(ROOT / ".venv/bin/ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "anullsrc", "-t", "1", str(p)],
                           check=True)
            app.analysis.write_tags(str(p), 90, "Cm", "Techno")          # its own
            st = p.stat()
            app.STORE.put(dict(app.STORE.get(str(app.DOWNLOAD_DIR / "base.mp3")), path=str(p), size=st.st_size, mtime=st.st_mtime))
            self.assertEqual(self.write(p), {"written": 1, "failed": []}, name)
            tags = mutagen.File(p).tags
            now = [tags[k][0] for k in keys]
            self.assertEqual([v.decode() if isinstance(v, bytes) else str(v) for v in now], ["127", "Am", "Dance"], name)

    def test_analyze_writes_over_a_different_value(self):
        a, b = self.song("one.mp3"), self.song("two.mp3")
        tags = EasyID3(a)
        tags["bpm"] = "99"
        tags.save()
        items = [{"i": i, "path": str(p), "status": "done", "result": {"bpm": 127.0, "key": "Am"}} for i, p in enumerate((a, b))]
        with mock.patch.dict(app.GRIDS.batches, {"t": {"id": "t", "items": items, "tags": None}}):
            r = app.app.test_client().post("/api/grid/batch/t/write-tags", json={}).get_json()
        self.assertEqual(r, {"written": 2, "failed": []})
        for p in (a, b):
            self.assertEqual((EasyID3(p)["bpm"], ID3(p)["TKEY"].text, EasyID3(p)["genre"]), (["127"], ["Am"], ["Music"]))   # genre isn't its job

    def test_your_grids_still_fit_after_tags_are_written(self):
        p, store = self.song("grid.mp3"), app.GRIDS.store
        os.utime(p, (1e9, 1e9))
        st = p.stat()
        app.STORE.update(str(p), size=st.st_size, mtime=st.st_mtime)
        store.put_edit(str(p), st.st_size, st.st_mtime, {"grid_edited": True})
        self.write(p)
        st = p.stat()
        self.assertTrue(store.get_edit(str(p), st.st_size, st.st_mtime))
        p.write_bytes(p.read_bytes() + b"other audio")      # a different file under that name: the old grid isn't its
        before = p.stat()
        os.utime(p, (2e9, 2e9))
        store.file_changed(str(p), before)
        self.assertIsNone(store.get_edit(str(p), p.stat().st_size, p.stat().st_mtime))

    def test_a_genre_you_picked_survives_reading_the_file_again(self):
        p = self.song("picked.mp3")
        app.STORE.update(str(p), genre="Afro House", genre_source="you")
        with mock.patch.object(app.ANALYZER, "_analyze", return_value={"bpm": 127.0}), \
                mock.patch.object(app.analysis, "lookup_genre", return_value="Dance"):
            app.ANALYZER._work(str(p))
        row = app.STORE.get(str(p))
        self.assertEqual((row["genre"], row["genre_source"]), ("Afro House", "you"))


class Escaping(unittest.TestCase):
    def test_every_escaper_covers_both_quotes(self):
        for f in ("app.js", "history.js", "media.js"):
            line = next(x for x in (ROOT / "static" / f).read_text().splitlines() if "const esc =" in x)
            for part in ("[&<>\"']", '"&":"&amp;"', '"<":"&lt;"', '">":"&gt;"', "'\"':\"&quot;\"", '"\'":"&#39;"'):
                self.assertIn(part, line, f)


class SoundPreview(unittest.TestCase):
    def test_only_tracks_the_search_found_can_be_played(self):
        p = app.DOWNLOAD_DIR / "found.mp3"
        subprocess.run([str(ROOT / ".venv/bin/ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "sine", "-t", "3", str(p)], check=True)
        other = p.with_name("other.mp3")
        other.write_bytes(p.read_bytes())
        c = app.app.test_client()
        with mock.patch.dict(setid.CTX["jobs"], {"x": {"id": "x", "sound": {"matches": [{"path": str(p)}], "ids": {}}}}):
            r = c.post("/api/setid/preview", json={"path": str(p)})
            self.assertEqual(r.status_code, 200)
            with c.get(r.get_json()["url"]) as clip:
                self.assertEqual((clip.status_code, clip.mimetype), (200, "audio/mpeg"))
            for bad in (str(other), "/etc/passwd", "", None, ["x"], {"a": 1}):
                self.assertEqual(c.post("/api/setid/preview", json={"path": bad}).status_code, 404, bad)


class LocalFilesOnly(unittest.TestCase):
    def test_every_audio_reader_locks_ffmpeg_to_local_files(self):
        p = str(app.DOWNLOAD_DIR / "x.mp3")
        Path(p).write_bytes(b"x")
        seen = []

        def run(cmd, **_):
            seen.append(cmd)
            return subprocess.CompletedProcess(cmd, 1, b"", b"")
        with mock.patch("subprocess.run", side_effect=run), \
                mock.patch.object(analysis, "find_drop", side_effect=analysis.find_drop):
            for read in (lambda: analysis.find_drop(p, "ffmpeg"), lambda: mediain.decode(p), lambda: setid._clip_wav(p, 0),
                         lambda: genresound._excerpts(p, "ffmpeg", 5), lambda: app.clip_of(p),
                         lambda: rbsend._audio_id(p), lambda: rbsend._opening(p)):
                with contextlib.suppress(RuntimeError):
                    read()
        self.assertGreaterEqual(len(seen), 8)
        for cmd in seen:
            i = cmd.index("-i")
            self.assertEqual(cmd[cmd.index("-protocol_whitelist"):][:2], ["-protocol_whitelist", "file"])
            self.assertLess(cmd.index("-protocol_whitelist"), i)
            self.assertEqual(cmd[i + 1], "file:" + p)

    def test_names_that_look_like_addresses_still_open(self):
        p = app.DOWNLOAD_DIR / "concat:a|b 100% #1.mp3"
        subprocess.run([str(ROOT / ".venv/bin/ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "sine", "-t", "3", "file:" + str(p)], check=True)
        self.assertGreater(mediain.decode(str(p)).shape[1], 44100 * 2)


class ReportedLog(unittest.TestCase):
    """What a bug report carries: where the fault is, without song names, links or drives."""
    def test_private_details_are_taken_out(self):
        lines = [
            "2026-12-24T07:00:00Z Traceback (most recent call last):",
            '  |   File "/Applications/Cloud9Music.app/Contents/Frameworks/setid.py", line 570, in _run',
            '  |     raise ValueError("not here")',
            '  |   File "/Volumes/SecretDrive/code/x.py", line 3, in go',
            "  | FileNotFoundError: [Errno 2] No such file or directory: '/Volumes/SecretDrive/Don't Tell.mp3' -> '/Users/pat/Secret Song.wav'",
            "2026-12-24T07:00:01Z ERROR: [youtube] ccccccccccc: Video unavailable, see https://www.youtube.com/watch?v=ccccccccccc&t=1",
            "2026-12-24T07:00:01Z ERROR: [soundcloud] some-artist/some-song: HTTP Error 404",
            "2026-12-24T07:00:02Z ERROR: [TikTok] 7000000000000000001: HTTP Error 403: Forbidden",
            "2026-12-24T07:00:03Z Couldn't open /Volumes/SecretDrive/Secret Artist/Secret Song",
            "2026-12-24T07:00:04Z Skipped Secret Artist - Secret Song.flac",
            "2026-12-24T07:00:05Z KeyError: \u201cSecret Song\u201d",
            "2026-12-24T07:00:05Z Unclosed 'Secret Song",
            "2026-12-24T07:00:05Z " + "Secret Song. " * 20000 + "x.mp3",
            "2026-12-24T07:00:06Z   |     Secret Song in a message that pretends to be code: 'Secret Song'",
        ]
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "app.log").write_text("\n".join(lines))
            out = beta.log_tail(Path(d))
        for private in ("Secret Song.", "Secret Artist", "SecretDrive", "Don't Tell", "/Users/", "pat/", "ccccccccccc", "some-",
                        "7000000000000000001", "watch?v"):
            self.assertNotIn(private, out)
        for useful in ("2026-12-24T07:00:00Z Traceback", "setid.py, line 570, in _run", 'raise ValueError("not here")', "x.py, line 3",
                       "FileNotFoundError: [Errno 2] No such file or directory", "[youtube]", "Video unavailable",
                       "www.youtube.com", "HTTP Error 403: Forbidden", "KeyError"):
            self.assertIn(useful, out)


class BackgroundFaults(unittest.TestCase):
    """A bug in a background job reaches app.log with its traceback; the window gets a sentence, not program text."""
    BUG = KeyError("bug_in_the_app")

    def check(self, log, shown):
        self.assertIn("Traceback", log)
        self.assertIn("bug_in_the_app", log)
        self.assertIn(PLAIN, shown)
        self.assertNotIn("bug_in_the_app", shown)

    def test_cloud_catch(self):
        j = {"id": "x", "status": "queued", "src": {}}
        with mock.patch.dict(setid.CTX, {"jobs": {"x": j}, "sem": threading.Lock()}), \
                mock.patch.object(setid, "_work", side_effect=self.BUG), mock.patch.object(setid, "_save"):
            log = logged(lambda: setid._run("x"))
        self.check(log, j["error"])

    def test_sound_search(self):
        j = {}
        with mock.patch.object(setid, "_sound_work", side_effect=self.BUG), mock.patch.object(setid, "_save"):
            log = logged(lambda: setid._sound_run(j))
        self.check(log, j["sound"]["error"])

    def test_a_message_meant_for_you_is_kept(self):
        j = {}
        with mock.patch.object(setid, "_sound_work", side_effect=RuntimeError("The set's audio isn't there any more.")), \
                mock.patch.object(setid, "_save"):
            logged(lambda: setid._sound_run(j))
        self.assertEqual(j["sound"]["error"], "The set's audio isn't there any more.")

    def test_stems(self):
        j = {"id": "x", "status": "queued"}
        q = mock.Mock()
        q.get.side_effect = ["x", SystemExit]
        with mock.patch.dict(stems.CTX, {"jobs": {"x": j}, "q": q, "work": TMP}), \
                mock.patch.object(stems, "_run", side_effect=self.BUG), mock.patch.object(stems, "_save_jobs"):
            def run():
                with self.assertRaises(SystemExit):
                    stems._worker()
            log = logged(run)
        self.check(log, j["error"])

    def batch(self, **analyzer):
        song = TMP / "x.mp3"
        song.write_bytes(b"x")
        it = {"path": str(song), "title": "x", "status": "queued", "i": 0}
        b = {"status": "running", "force": False, "opts_key": "k", "options": {}, "items": [it]}
        runner = mock.Mock(**analyzer)
        log = logged(lambda: gridjobs.Batches._run(runner, b, it))
        self.assertEqual(it["status"], "error")
        self.check(log, it["error"])
        runner._finish.assert_called_once()

    def test_analyze(self):
        self.batch(**{"store.get.return_value": None, "_analyze.side_effect": self.BUG})

    def test_analyze_when_saving_fails(self):
        self.batch(**{"store.get.return_value": None, "store.put.side_effect": self.BUG})

    def test_lyrics(self):
        song, store = TMP / "y.mp3", mock.Mock()
        song.write_bytes(b"x")
        with mock.patch.dict(lyrics.CTX, {"store": store, "analyzer": mock.Mock(pending=set())}), \
                mock.patch.object(lyrics, "check", side_effect=self.BUG):
            log = logged(lambda: lyrics._run(str(song)))
        self.check(log, store.update.call_args.kwargs["lyrics_note"])

    def test_download_link(self):
        dl = app.downloader
        dl.jobs["j"] = {"id": "j", "status": "resolving", "tracks": []}
        with mock.patch.object(dl, "new_ydl", side_effect=self.BUG):
            log = logged(lambda: dl.resolve_job("j", "https://www.youtube.com/watch?v=x", "mp3"))
        self.check(log, dl.jobs.pop("j")["error"])


class OddRequests(unittest.TestCase):
    def setUp(self):
        self.c = app.app.test_client()

    def test_a_body_that_is_not_an_object_is_refused(self):
        for url in ("/api/history/reveal", "/api/setid", "/api/music/write-tags"):
            for body in ("[1]", '"x"', "7", "null", "{broken"):
                r = self.c.post(url, data=body, content_type="application/json")
                self.assertEqual(r.status_code, 400, (url, body))
                self.assertTrue(r.get_json()["error"])

    def test_a_crash_is_answered_in_plain_words_and_logged(self):
        out = io.StringIO()
        with self.assertLogs(app.app.logger, "ERROR") as log, contextlib.redirect_stderr(out):
            r = self.c.post("/api/grid/reveal", json={"path": {"a": 1}})
        self.assertEqual(r.status_code, 500)
        self.assertIn(PLAIN, r.get_json()["error"])
        self.assertIn("Traceback", "\n".join(log.output))

    def test_the_window_can_still_report_a_blocked_script(self):
        r = self.c.post("/api/csp-report", data='{"csp-report":{}}', content_type="application/csp-report")
        self.assertEqual(r.status_code, 204)


class Updates(unittest.TestCase):
    """A download whose SHA-256 doesn't match the package index's is refused: nothing unpacked, nothing switched on."""
    def update(self, tampered=None):
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            z.writestr("yt_dlp/__init__.py", "x = 1")
        whl, base = b.getvalue(), Path(tempfile.mkdtemp())

        def get(url, timeout=30):
            if url.endswith(".whl"):
                return whl + (b"!" if tampered and url.endswith(tampered) else b"")
            n = "yt-dlp-ejs" if "ejs" in url else "yt-dlp"
            return json.dumps({"info": {"version": "2099.1.1", "requires_dist": ["yt-dlp-ejs==1.0; extra=='default'"]}, "urls": [
                {"packagetype": "bdist_wheel", "filename": n + "-py3-none-any.whl", "url": f"https://x/{n}.whl",
                 "digests": {"sha256": hashlib.sha256(whl).hexdigest()}}]}).encode()
        with mock.patch.object(updater, "_get", get):
            return updater.update(base, "2026.1.1"), base

    def test_genuine(self):
        r, base = self.update()
        self.assertIsNone(r["error"])
        self.assertEqual(updater.active_dir(base).name, "2099.1.1")

    def test_tampered(self):
        for name in ("/yt-dlp.whl", "/yt-dlp-ejs.whl"):
            r, base = self.update(name)
            self.assertIn("Checksum mismatch", r["error"])
            self.assertEqual(list(base.iterdir()), [], name)


if __name__ == "__main__":
    unittest.main()
