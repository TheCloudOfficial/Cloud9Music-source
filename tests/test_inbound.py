"""What comes in from outside can't point the app somewhere else: files that aren't songs, links to unknown addresses,
cookies of other sites. Everything here stays on this Mac (a listener on 127.0.0.1).

Run: .venv/bin/python -m unittest tests.test_inbound
"""
import os
import socket
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp()).resolve()
os.environ.update(MD_DATA_DIR=str(TMP / "data"), DOWNLOAD_DIR=str(TMP / "music"),
                  SETTINGS_FILE=str(TMP / "settings.json"), C9_SERVICE="", MD_BIN_DIR=str(ROOT / ".venv" / "bin"))
(TMP / "data").mkdir()
import app  # noqa: E402
import analysis  # noqa: E402
import audiofile  # noqa: E402
import beatgrid  # noqa: E402
import downloader  # noqa: E402
import structure  # noqa: E402
import waveform  # noqa: E402

FFMPEG = str(ROOT / ".venv/bin/ffmpeg")


class Listener:
    """Counts who connects to 127.0.0.1, and hangs up."""
    def __enter__(self):
        self.s = socket.create_server(("127.0.0.1", 0))
        self.port, self.hits = self.s.getsockname()[1], 0
        threading.Thread(target=self.run, daemon=True).start()
        return self

    def run(self):
        while True:
            try:
                c, _ = self.s.accept()
            except OSError:
                return
            self.hits += 1
            c.close()

    def __exit__(self, *_):
        self.s.close()


def song(name, *args):
    p = TMP / name
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "sine=440", "-t", "6", *args, str(p)], check=True)
    return p


class FakeSongs(unittest.TestCase):
    def test_a_playlist_named_like_a_song_contacts_nobody(self):
        mp3 = song("real.mp3").read_bytes()
        with Listener() as net:
            hls = (f"#EXTM3U\n#EXT-X-TARGETDURATION:5\n#EXTINF:5,\nhttp://127.0.0.1:{net.port}/a.ts\n#EXT-X-ENDLIST\n").encode()
            body = b"\0" * 40
            tag = b"ID3\x04\0\0\0\0\0" + bytes([len(body)]) + body
            fakes = {
                "plain": hls, "tagged": tag + hls, "two tags": tag + tag + hls, "with a real song after it": hls + mp3,
                "concat": f"ffconcat version 1.0\nfile http://127.0.0.1:{net.port}/a.mp3\n".encode(),
                "stream": (f"v=0\r\no=- 0 0 IN IP4 127.0.0.1\r\ns=x\r\nc=IN IP4 127.0.0.1\r\nt=0 0\r\n"
                           f"m=audio {net.port} RTP/AVP 0\r\n").encode(),
                "stream, after a zero byte": (b"v=0\ns=x\n c=IN IP4 127.0.0.1\nm=audio 5004 RTP/AVP 0\nx\0\n"
                                              b"c=IN IP4 127.0.0.1\n"),
                "stream, far in": b"v=0\ns=\xff\n" + b"a=x\n" * 20000 + b"c=IN IP4 127.0.0.1\nm=audio 5004 RTP/AVP 0\n",
                "text": b"just some words\n" * 20, "empty": b""}
            # the danger is real: Essentia by itself does connect (in its own process: it can wait there forever)
            (TMP / "control.mp3").write_bytes(hls)
            try:
                subprocess.run([sys.executable, "-c", "import sys, essentia.standard as es; es.MonoLoader(filename=sys.argv[1])()",
                                str(TMP / "control.mp3")], capture_output=True, timeout=20)
            except subprocess.TimeoutExpired:
                pass
            self.assertGreater(net.hits, 0, "control")
            net.hits = 0
            for name, data in fakes.items():
                for ext in ("mp3", "m4a", "wav"):
                    p = TMP / f"fake.{ext}"
                    p.write_bytes(data)
                    for read in (analysis._load, beatgrid.analyze, waveform._compute, lambda f: structure.reanalyze(f, [], 6)):
                        with self.assertRaisesRegex(RuntimeError, "Couldn't read the audio", msg=f"{name} {ext}"):
                            read(str(p))
            self.assertEqual(net.hits, 0)

    def test_real_songs_still_load(self):
        mp3 = song("a.mp3", "-metadata", "title=T")
        files = [mp3, song("a.m4a"), song("a.wav"), song("a.aiff"), song("a.flac"), song("a.mp4", "-c:a", "aac")]
        files.append(TMP / "zeros.mp3")
        files[-1].write_bytes(b"\0" * 3000 + song("plain.mp3", "-id3v2_version", "0").read_bytes())
        big = TMP / "cover.mp3"                                    # a large picture in the tag
        n = 300_000
        big.write_bytes(b"ID3\x04\0\0" + bytes([n >> 21 & 127, n >> 14 & 127, n >> 7 & 127, n & 127]) + b"\0" * n
                        + song("plain.mp3", "-id3v2_version", "0").read_bytes())
        for f in files + [big]:
            self.assertAlmostEqual(len(audiofile.load(str(f))) / 44100, 6, delta=0.2, msg=f.name)


class Links(unittest.TestCase):
    def info(self, url):
        with app.new_ydl(app.base_opts() | {"skip_download": True}) as ydl:
            return ydl.extract_info(url, download=False)

    def test_unknown_addresses_are_never_contacted(self):
        with Listener() as net:
            here = f"http://127.0.0.1:{net.port}"
            for path in ("/", "/song.mp3", "/live.m3u8", "/Mediasite/Play/" + "0" * 32,
                         "/Mediasite/Catalog/catalogs/x", "/Mediasite/Catalog/Full/" + "0" * 32):
                with self.assertRaises(app.yt_dlp.utils.DownloadError) as e:
                    self.info(here + path)
                self.assertEqual(downloader.friendly_error(str(e.exception)),
                                 "That link isn't supported. Paste a link to a song, playlist, set or album.")
            self.assertEqual(net.hits, 0)

    def test_a_list_that_points_home_is_refused_too(self):
        with Listener() as net, app.new_ydl(app.base_opts()) as ydl:
            for kind in ("url", "url_transparent"):
                for more in ({}, {"ie_key": "Generic"}):
                    with self.assertRaises(app.yt_dlp.utils.DownloadError) as e:
                        ydl.process_ie_result({"_type": kind, "url": f"http://127.0.0.1:{net.port}/a.mp3", **more}, download=False)
                    self.assertIn("That link isn't supported", downloader.friendly_error(str(e.exception)))
            self.assertEqual(net.hits, 0)

    def test_the_supported_sites_have_a_reader(self):
        with app.new_ydl(app.base_opts()) as ydl:
            for u in ("https://soundcloud.com/a/b", "https://youtu.be/dQw4w9WgXcQ", "https://vm.tiktok.com/ZMabc/", "https://t.co/abc",
                      "https://www.mixcloud.com/a/b/", "https://www.instagram.com/reel/abc/", "https://clips.twitch.tv/Abc",
                      "https://x.com/a/status/1", "https://artist.bandcamp.com/track/x", "https://www.facebook.com/reel/1234",
                      "ytsearch10:artist song"):
                self.assertNotEqual(next(k for k, ie in ydl._ies.items() if ie.suitable(u)), "UnsupportedURL", u)

    def test_share_links_are_followed_to_their_own_site_only(self):
        for short, to, opened in (
                ("https://on.soundcloud.com/AbC", "https://soundcloud.com/a/b", True),
                ("https://fb.watch/abc/", "https://www.facebook.com/watch/?v=1", True),
                ("https://www.facebook.com/share/v/1AbC/", "https://www.facebook.com/reel/1", True),
                ("https://on.soundcloud.com/AbC", "http://192.168.1.1/a.mp3", False),
                ("https://on.soundcloud.com/AbC", "https://soundcloud.com.evil.com/a/b", False),
                ("https://soundcloud.com/a/b", None, False)):
            page = mock.MagicMock(url=to)
            page.__enter__.return_value = page
            with app.new_ydl(app.base_opts()) as ydl, mock.patch.object(ydl, "urlopen", return_value=page) as get, \
                    mock.patch.object(app.yt_dlp.YoutubeDL, "extract_info") as read:
                ydl.extract_info(short, download=False)
            read.assert_called_once_with(to if opened else short, download=False)
            self.assertEqual(get.called, to is not None)


class Cookies(unittest.TestCase):
    def test_only_the_named_sites(self):
        taken = ("x.com", ".x.com", "api.x.com", ".youtube.com", "accounts.google.com", "SoundCloud.com")
        left = ("netflix.com", ".dropbox.com", "notyoutube.com", "x.com.evil.com", "", None)
        for d in taken:
            self.assertTrue(app.on_site(d, *app.COOKIE_DOMAINS), d)
        for d in left:
            self.assertFalse(app.on_site(d, *app.COOKIE_DOMAINS), d)
        jar = [types.SimpleNamespace(domain=d, path="/", name="n") for d in ("netflix.com", ".x.com")]
        with mock.patch.object(app, "extract_cookies_from_browser", return_value=jar), \
                mock.patch.object(app, "YoutubeDLCookieJar") as kept:
            app.load_browser_signin("chrome")
        self.addCleanup(app.load_browser_signin, None)
        self.assertEqual([c.args[0].domain for c in kept().set_cookie.call_args_list], [".x.com"])


if __name__ == "__main__":
    unittest.main()
