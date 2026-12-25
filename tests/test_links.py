"""Which pasted links Stems and Cloud Catch take: one post, video or set per link, from the supported sites.

Run: .venv/bin/python -m unittest tests.test_links
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import mediain  # noqa: E402


class Links(unittest.TestCase):
    def test_taken(self):
        for u in ("https://www.youtube.com/watch?v=abc", "https://youtu.be/abc", "https://soundcloud.com/a/b",
                  "https://on.soundcloud.com/xyz", "https://www.tiktok.com/@dj.name/video/7000000000000000002",
                  "https://www.tiktok.com/@dj/video/72534?is_from_webapp=1", "https://vm.tiktok.com/ZMabc123/",
                  "https://vt.tiktok.com/ZSabc/", "https://www.tiktok.com/t/ZTabc/", "https://m.tiktok.com/@a/video/1",
                  "https://www.mixcloud.com/dj/live-at-club-2026/", "https://www.instagram.com/reel/Cx1abc/",
                  "https://www.instagram.com/p/Bkfu/", "https://www.instagram.com/dj/reel/Cx1/",
                  "https://www.twitch.tv/videos/11230755", "https://www.twitch.tv/dj/clip/FunnyClip",
                  "https://clips.twitch.tv/FunnyClip", "https://x.com/dj/status/1700000000000",
                  "https://twitter.com/dj/status/17", "https://www.facebook.com/watch/?v=100000000000001",
                  "https://www.facebook.com/reel/1234", "https://www.facebook.com/dj/videos/1234/",
                  "https://www.facebook.com/share/v/1AbC/", "https://fb.watch/abc123/"):
            self.assertTrue(mediain.is_link(u), u)

    def test_refused(self):
        for u in ("https://www.tiktok.com/@dj.name", "https://www.tiktok.com/tag/house", "https://www.tiktok.com/",
                  "https://www.mixcloud.com/dj/", "https://www.instagram.com/dj/", "https://www.twitch.tv/dj",
                  "https://x.com/dj", "https://www.facebook.com/dj", "https://www.facebook.com/",
                  "https://evil.com/tiktok.com/@a/video/1", "https://tiktok.com.evil.com/@a/video/1",
                  "https://open.spotify.com/track/x", "ftp://youtube.com/x"):
            self.assertFalse(mediain.is_link(u), u)


class YouTubeMix(unittest.TestCase):
    def test_mix_links_mean_one_song(self):
        import downloader
        for u in ("https://www.youtube.com/watch?v=aaaaaaaaaaa&list=RDaaaaaaaaaaa&start_radio=1",
                  "https://www.youtube.com/watch?v=bbbbbbbbbbb&list=RDbbbbbbbbbb", "https://youtu.be/abc?list=RDabc",
                  "https://music.youtube.com/watch?v=abc&list=RDAMVMabc", "https://m.youtube.com/watch?v=a&list=RDa"):
            self.assertTrue(downloader.is_youtube_mix(u), u)
        for u in ("https://www.youtube.com/watch?v=abc&list=PLx9", "https://www.youtube.com/playlist?list=PLx9",
                  "https://www.youtube.com/playlist?list=RDCLAK5uy", "https://music.youtube.com/playlist?list=OLAK5uy",
                  "https://www.youtube.com/watch?v=abc", "https://soundcloud.com/a/sets/b?list=RDx"):
            self.assertFalse(downloader.is_youtube_mix(u), u)



class DownloadTabProfiles(unittest.TestCase):
    def test_profile_pages_are_refused(self):
        import downloader
        for u in ("https://www.youtube.com/@djname", "https://www.youtube.com/@djname/videos",
                  "https://www.youtube.com/channel/UCabc", "https://www.youtube.com/c/djname",
                  "https://music.youtube.com/channel/UCabc", "https://soundcloud.com/djname",
                  "https://soundcloud.com/djname/tracks", "https://soundcloud.com/djname/likes",
                  "https://soundcloud.com/djname/sets", "https://soundcloud.com/discover",
                  "https://www.mixcloud.com/djname/", "https://www.mixcloud.com/djname/uploads/",
                  "https://open.spotify.com/artist/abc", "https://music.apple.com/us/artist/x/123",
                  "https://www.tiktok.com/@dj", "https://www.instagram.com/dj/", "https://x.com/dj",
                  "https://www.facebook.com/dj", "https://www.twitch.tv/dj"):
            self.assertTrue(downloader.is_profile_page(u), u)

    def test_songs_playlists_sets_and_albums_still_work(self):
        import downloader
        for u in ("https://www.youtube.com/watch?v=abc", "https://youtu.be/abc", "https://www.youtube.com/shorts/abc",
                  "https://www.youtube.com/playlist?list=PLx", "https://music.youtube.com/playlist?list=OLAKx",
                  "https://soundcloud.com/djname/track-name", "https://soundcloud.com/djname/sets/my-set",
                  "https://on.soundcloud.com/abc", "https://www.mixcloud.com/djname/live-set/",
                  "https://open.spotify.com/playlist/abc", "https://open.spotify.com/album/abc",
                  "https://music.apple.com/us/album/x/123", "https://www.tiktok.com/@dj/video/123",
                  "https://www.instagram.com/reel/abc/", "https://bandcamp.com/x"):
            self.assertFalse(downloader.is_profile_page(u), u)


class GenreLookupNames(unittest.TestCase):
    def test_artist_and_title_come_from_the_title_when_the_uploader_is_the_artist(self):
        import analysis
        self.assertEqual(analysis.lookup_names("VeryHouseMusic", "Nora & Finch - Night Bus (Extended Mix)")[0],
                         ("Nora", "Night Bus"))
        self.assertEqual(analysis.lookup_names("Disclosure", "You & Me ＊FREE DOWNLOAD＊"), [("Disclosure", "You & Me")])
        self.assertEqual(analysis.lookup_names("Kanye West", "Love Lockdown")[0], ("Kanye West", "Love Lockdown"))
        names = analysis.lookup_names("Some Artist", "Song - Radio Edit")          # a real title with a dash:
        self.assertIn(("Some Artist", "Song - Radio Edit"), names)                 # the tags are tried too
        self.assertEqual(analysis.lookup_names("x", ""), [])


if __name__ == "__main__":
    unittest.main()
