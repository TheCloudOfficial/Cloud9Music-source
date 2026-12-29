"""Sending a crate to Serato DJ 4: its own library is written, the older Serato files are not, and Undo.

Run: .venv/bin/python -m unittest tests.test_serato4_crate
"""
import errno
import io
import json
import os
import sys
import tempfile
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
import serato  # noqa: E402
from libsync.engine import Engine  # noqa: E402
from libsync.safety import SyncError  # noqa: E402
from libsync.sources import ListSource  # noqa: E402
from tests.libsync_helpers import SyncCase  # noqa: E402


class Serato4Case(SyncCase):
    def setUp(self):
        super().setUp()
        self.main = self.tmp / "_Serato_"
        (self.main / "Subcrates").mkdir(parents=True)
        (self.main / "database V2").write_bytes(serato._rec("vrsn", serato._txt(serato.DB_HEADER)))
        self.data = self.tmp / "appdata"
        self.apps = []
        for name, value in (("LIBRARY4", self.root), ("MAIN", self.main), ("running", lambda: False),
                            ("running_dj_apps", lambda: self.apps)):
            self.patch(f"serato.{name}", value)
        self.old_files, self.music = self.files(self.main), self.files(self.tmp / "music")
        self.addCleanup(lambda: self.assertEqual(self.files(self.main), self.old_files))

    @staticmethod
    def files(folder):
        return {str(p): (p.read_bytes(), p.stat().st_mtime_ns) for p in folder.rglob("*") if p.is_file()}

    def send(self, name, *songs):
        return serato.send_crate(name, [{"path": str(s), "title": s.stem.title()} for s in songs], self.data)

    def backups(self):
        folder = self.data / "serato-backups"
        return sorted(folder.iterdir()) if folder.exists() else []

    def crates(self):
        return [name for name, in self.serato("select name from container where type=1 order by id")]


class Send(Serato4Case):
    def test_the_crate_lands_in_serato_4_and_only_there(self):
        report = self.send("Friday", *self.songs[:2])
        self.assertEqual(self.serato("select c.name,p.name from container c join container p on p.id=c.parent_id "
                                     "where c.type=1 order by c.id"),
                         [("Cloud9Music", "Serato Library root"), ("Friday", "Cloud9Music")])
        self.assertEqual(self.crate("Friday"), [str(s) for s in self.songs[:2]])
        self.assertEqual({k: report[k] for k in ("crate", "songs", "added", "libraries", "missing", "skipped", "note")},
                         {"crate": "Cloud9Music › Friday", "songs": 2, "added": 2, "libraries": ["this Mac"],
                          "missing": [], "skipped": [], "note": ""})
        manifest = json.loads((Path(report["backup"]) / "manifest.json").read_text())
        self.assertEqual(manifest["kind"], "serato4")
        self.assertTrue((self.data / "sync" / "jobs" / manifest["id"] / "journal.json").is_file())

    def test_no_music_file_is_changed_copied_or_added(self):
        self.send("Friday", *self.songs)
        self.assertEqual(self.files(self.tmp / "music"), self.music)
        self.assertEqual([p for p in self.tmp.rglob("*.wav") if p.parent != self.tmp / "music"], [])

    def test_a_second_set_keeps_the_first_and_the_same_name_replaces_its_songs(self):
        self.send("Friday", *self.songs[:2])
        self.send("Saturday", self.songs[0])
        report = self.send("Friday", self.songs[2])
        self.assertEqual(self.crates(), ["Cloud9Music", "Friday", "Saturday"])
        self.assertEqual(self.crate("Friday"), [str(self.songs[2])])
        self.assertEqual(self.crate("Saturday"), [str(self.songs[0])])
        self.assertEqual((report["crate"], report["note"]), ("Cloud9Music › Friday", ""))

    def test_a_crate_edited_in_serato_stays_and_the_report_says_so(self):
        self.send("Friday", *self.songs[:2])
        self.serato("delete from container_asset where list_order=2")
        report = self.send("Friday", self.songs[2])
        self.assertEqual(self.crate("Friday"), [str(self.songs[0])])
        self.assertEqual(self.crate("Friday (2)"), [str(self.songs[2])])
        self.assertEqual(report["crate"], "Cloud9Music › Friday (2)")
        self.assertIn("changed or removed the crate", report["note"])
        self.assertEqual(self.crates(), ["Cloud9Music", "Friday", "Friday (2)"])

    def test_a_crate_renamed_in_serato_is_mentioned_too(self):
        self.send("Friday", self.songs[0])
        self.serato("update container set name='My Friday' where name='Friday'")
        report = self.send("Friday", self.songs[1])
        self.assertEqual(self.crate("My Friday"), [str(self.songs[0])])
        self.assertEqual(report["crate"], "Cloud9Music › Friday")
        self.assertIn("changed or removed the crate", report["note"])

    def test_a_name_serato_already_uses_is_explained(self):
        self.send("Friday", self.songs[0])
        report = self.send("FRIDAY", self.songs[1])
        self.assertEqual(report["crate"], "Cloud9Music › FRIDAY (2)")
        self.assertIn("already has a crate called “Friday”", report["note"])

    def test_a_song_serato_already_has_keeps_its_details_and_a_new_one_arrives_with_them(self):
        details = "select name,artist,genre,bpm,key from asset where file_name=?"
        self.send("Friday", self.songs[0])
        self.serato("update asset set name='DJ title',artist='DJ',genre='Mine',bpm=99,key='Bm',comments='Peak',"
                    "rating=0.8,file_size=1")
        known = self.serato("select * from asset")
        app_details = {"title": "App title", "artist": "App", "genre": "House", "bpm": 128, "key": "Am", "duration": 9}
        report = serato.send_crate("Saturday", [{"path": str(s), **app_details} for s in self.songs[:2]], self.data)
        self.assertEqual(self.serato("select * from asset where file_name='one.wav'"), known)
        self.assertEqual(self.serato(details, "two.wav"), [("App title", "App", "House", 128, "Am")])
        self.assertEqual(self.crate("Saturday"), [str(s) for s in self.songs[:2]])
        self.assertEqual((report["songs"], report["added"]), (2, 1))

    def test_songs_that_cannot_be_sent_are_listed_with_the_reason(self):
        real = self.patch("libsync.serato_library.outside_library_volume")
        real.side_effect = lambda path: path == str(self.songs[1])
        report = serato.send_crate("Friday", [
            {"path": str(self.songs[0]), "title": "One"}, {"path": str(self.songs[1]), "title": "On a drive"},
            {"path": str(self.tmp / "gone.mp3"), "title": "Gone"}, {"title": "Never downloaded"}], self.data)
        self.assertEqual((report["songs"], sorted(report["missing"])), (1, ["Gone", "Never downloaded", "On a drive"]))
        why = {s["title"]: s["why"] for s in report["skipped"]}
        self.assertIn("external drive", why["On a drive"])
        self.assertIn("isn't on this Mac", why["Gone"])
        self.assertEqual(why["Gone"], why["Never downloaded"])
        self.assertEqual(self.crate("Friday"), [str(self.songs[0])])

    def test_a_cloud_only_song_serato_has_keeps_its_place_and_a_new_one_is_listed(self):
        self.send("Friday", *self.songs[:2])
        self.put_in_cloud(self.songs[1], self.songs[2])
        report = self.send("Friday", self.songs[1], self.songs[0], self.songs[2])
        self.assertEqual(self.crate("Friday"), [str(self.songs[1]), str(self.songs[0])])
        self.assertEqual((report["songs"], report["missing"]), (2, ["Three"]))
        self.assertIn("in the cloud", report["skipped"][0]["why"])

    def test_a_set_that_is_already_there_leaves_nothing_to_undo(self):
        self.send("Friday", self.songs[0])
        before, backups = self.root.read_bytes(), self.backups()
        report = self.send("Friday", self.songs[0])
        self.assertEqual((report["backup"], report["songs"]), (None, 1))
        self.assertEqual((self.root.read_bytes(), self.backups()), (before, backups))


class Refusals(Serato4Case):
    def refused(self, text, name="Friday", songs=None):
        before = self.root.read_bytes()
        with self.assertRaisesRegex(serato.SendError, text):
            self.send(name, *(self.songs if songs is None else songs))
        self.assertEqual(self.root.read_bytes(), before)
        self.assertEqual(self.backups(), [])

    def test_a_newer_library_is_refused(self):
        self.serato("pragma user_version=203")
        self.refused("This version of Serato DJ stores its library in a way Cloud9Music doesn't know yet, "
                     "so nothing was changed.")

    def test_a_damaged_library_never_falls_back_to_the_old_files(self):
        self.root.write_bytes(b"not a database" * 100)
        self.refused("couldn't read your Serato library")

    def test_a_library_on_a_drive_that_is_away_never_falls_back_to_the_old_files(self):
        away = self.tmp / "away.sqlite"
        self.root.rename(away)
        self.root.symlink_to(self.tmp / "Drive" / "root.sqlite")
        with self.assertRaisesRegex(serato.SendError, "can't find"):
            self.send("Friday", *self.songs)

    def test_no_usable_song_shows_the_engines_message(self):
        self.refused("None of these songs are on this Mac", songs=[self.tmp / "gone.wav"])

    def test_a_set_needs_a_name(self):
        for name in ("", "  \n"):
            self.refused("name", name)
        self.patch("serato.LIBRARY4", self.tmp / "none.sqlite")
        self.refused("name", "")

    def test_serato_opened_during_the_check_is_named(self):
        self.apps = ["Serato DJ Pro"]
        self.refused("Quit Serato DJ Pro first")

    def test_rekordbox_may_stay_open(self):
        self.apps = ["rekordbox"]
        self.assertEqual(self.send("Friday", self.songs[0])["songs"], 1)
        serato.undo(self.data)
        self.assertEqual(self.root.read_bytes(), self.before)

    def test_a_failed_write_is_put_back_and_leaves_nothing_to_undo(self):
        with mock.patch.object(Engine, "_save_ownership", side_effect=[SyncError("No luck."), None]):
            self.refused("were put back. No luck.")
        with mock.patch.object(Engine, "_save_ownership", side_effect=[OSError("Broken."), None]):
            self.refused("were put back. Broken.")
        self.assertEqual(self.send("Friday", self.songs[0])["songs"], 1)

    def test_a_sync_that_is_still_running_is_not_taken_for_one_that_was_cut_off(self):
        running, said = Engine(self.data / "sync", "1.2.3", process_check=lambda: None), []

        def send_meanwhile(*_):
            with self.assertRaises(serato.SendError) as caught:
                self.send("Saturday", self.songs[1])
            said.append(str(caught.exception))

        report = running.preview(self.settings, None, source=ListSource("Friday", [{"path": str(self.songs[0])}]),
                                 tags=False)
        with mock.patch.object(running, "_save_ownership", side_effect=send_meanwhile):
            running.apply(report["id"], tags=False)
        self.assertEqual(said, ["Another sync is running. Wait for it to finish, then try again."])
        self.assertEqual(self.backups(), [])

    def test_a_library_that_cannot_be_opened_or_written_gets_a_next_step(self):
        for target, mode, usual in ((self.root, 0o000, 0o600), (self.root.parent, 0o555, 0o755)):
            with self.subTest(target=target.name):
                target.chmod(mode)
                try:
                    with self.assertRaises(serato.SendError) as caught:
                        self.send("Friday", self.songs[0])
                finally:
                    target.chmod(usual)
                self.assertRegex(str(caught.exception), "^Cloud9Music isn't allowed to change your Serato library: "
                                 r".*root\.sqlite\. In Finder, check Sharing & Permissions .*, then ")
                self.assertEqual((self.root.read_bytes(), self.backups()), (self.before, []))

    def test_a_library_on_a_failing_disk_gets_a_next_step(self):
        broken = OSError(errno.EIO, "Input/output error", str(self.root))
        with mock.patch.object(sys, "stderr", io.StringIO()) as log, \
                mock.patch("libsync.engine.snapshot", side_effect=broken):
            self.refused(r"^Cloud9Music couldn't open or change your Serato library \(Input/output error\)\. "
                         "Make sure you can .*, then try again.$")
        self.assertIn("OSError", log.getvalue())

    def test_a_full_disk_is_named(self):
        for where, file in (("engine.replace_unchanged", None), ("engine.snapshot", str(self.root)),
                            ("engine.snapshot", str(self.data / "before.sqlite"))):
            full = OSError(errno.ENOSPC, "No space left on device", file)
            with self.subTest(where=where), mock.patch(f"libsync.{where}", side_effect=full):
                self.refused("disk.* is full. Free some space on it, then try again.$")

    def test_a_full_disk_outside_the_engine_is_named(self):
        full = OSError(errno.ENOSPC, "No space left on device")
        with mock.patch.object(serato, "_atomic", side_effect=full):
            self.refused("disk is full. Free some space on it, then try again.$")
        with mock.patch.object(serato, "Engine", side_effect=full):
            self.refused("disk is full. Free some space on it, then try again.$")
        self.patch("serato.LIBRARY4", self.tmp / "none.sqlite")
        with mock.patch.object(serato, "_atomic", side_effect=full), \
                self.assertRaisesRegex(serato.SendError, "disk is full. Free some space on it, then try again.$"):
            self.send("Friday", self.songs[0])

    def test_an_unexpected_error_is_logged_and_shown_in_plain_words(self):
        log = io.StringIO()
        with mock.patch.object(Engine, "preview", side_effect=KeyError("tracks")), \
                mock.patch.object(sys, "stderr", log):
            self.refused("Something went wrong inside Cloud9Music")
        self.assertIn("KeyError", log.getvalue())


class Undo(Serato4Case):
    def test_undo_takes_the_newest_send_back_first(self):
        self.send("Friday", *self.songs[:2])
        after_first = self.root.read_bytes()
        self.send("Saturday", self.songs[2])
        self.assertEqual(serato.undo(self.data)["undone"], "Cloud9Music › Saturday")
        self.assertEqual(self.root.read_bytes(), after_first)
        self.assertEqual(serato.undo(self.data)["undone"], "Cloud9Music › Friday")
        self.assertEqual((self.root.read_bytes(), self.backups()), (self.before, []))
        with self.assertRaisesRegex(serato.SendError, "nothing to undo"):
            serato.undo(self.data)

    def test_undo_refuses_newer_edits_and_says_where_the_choice_is(self):
        self.send("Friday", self.songs[0])
        self.serato("update container set name='Mine' where name='Friday'")
        edited, backups = self.root.read_bytes(), self.backups()
        with self.assertRaisesRegex(serato.SendError, "would lose those newer edits.*Sync tab"):
            serato.undo(self.data)
        self.assertEqual((self.root.read_bytes(), self.backups()), (edited, backups))

    def settle(self, **options):
        engine = Engine(self.data / "sync", "1.2.3", process_check=lambda: None)
        engine.restore(engine.history()[0]["id"], **options)

    def test_a_send_settled_in_the_sync_tab_never_undoes_the_one_before_it_unasked(self):
        for keep in (False, True):
            with self.subTest(keep=keep):
                self.send("Friday", self.songs[0])
                self.send("Saturday", self.songs[1])
                if keep:
                    self.serato("update container set name='Mine' where name='Saturday'")
                self.settle(keep_changes=keep)
                left = self.root.read_bytes()
                with self.assertRaisesRegex(serato.SendError, "nothing left to undo.*Saturday.*Use Undo again"):
                    serato.undo(self.data)
                self.assertEqual(self.root.read_bytes(), left)
                self.assertEqual(len(self.backups()), 1)
                if not keep:
                    serato.undo(self.data)

    def test_a_damaged_record_does_not_block_older_sends(self):
        self.send("Friday", self.songs[0])
        report = self.send("Friday", self.songs[0], self.songs[1])
        ident = json.loads((Path(report["backup"]) / "manifest.json").read_text())["id"]
        (self.data / "sync" / "jobs" / ident / "journal.json").write_text("{")
        with self.assertRaisesRegex(serato.SendError, "record of this sync is damaged"):
            serato.undo(self.data)
        self.assertEqual(len(self.backups()), 1)

    def test_a_send_cut_off_halfway_is_finished_by_undo(self):
        with mock.patch.object(Engine, "_save_ownership", side_effect=SystemExit), self.assertRaises(SystemExit):
            self.send("Friday", self.songs[0])
        self.assertNotEqual(self.root.read_bytes(), self.before)
        with self.assertRaisesRegex(serato.SendError, "cut off.*Sync tab"):
            self.send("Saturday", self.songs[1])
        with self.assertRaises(serato.SendError) as caught:
            self.send("Saturday", self.tmp / "gone.wav")
        self.assertIn("None of these songs are on this Mac", str(caught.exception))
        self.assertNotIn("Sync tab", str(caught.exception))
        self.assertEqual(len(self.backups()), 1)
        serato.undo(self.data)
        self.assertEqual((self.root.read_bytes(), self.backups()), (self.before, []))

    def test_undo_in_a_folder_that_cannot_be_written_keeps_its_undo(self):
        self.send("Friday", self.songs[0])
        self.root.parent.chmod(0o555)
        try:
            with self.assertRaisesRegex(serato.SendError, "isn't allowed to change your Serato library: .*In Finder, "
                                        "check Sharing & Permissions .*, then use Undo again"):
                serato.undo(self.data)
        finally:
            self.root.parent.chmod(0o755)
        self.assertEqual(len(self.backups()), 1)
        serato.undo(self.data)
        self.assertEqual((self.root.read_bytes(), self.backups()), (self.before, []))

    def test_a_send_that_could_not_be_put_back_keeps_its_undo(self):
        with mock.patch.object(Engine, "_save_ownership", side_effect=OSError("broken")), \
                mock.patch.object(Engine, "_restore", side_effect=SyncError("Not now.")), \
                self.assertRaisesRegex(serato.SendError, "couldn't put everything back yet.*Sync tab"):
            self.send("Friday", self.songs[0])
        serato.undo(self.data)
        self.assertEqual((self.root.read_bytes(), self.backups()), (self.before, []))


class WithoutSerato4(Serato4Case):
    def test_the_old_files_are_written_as_before(self):
        self.patch("serato.LIBRARY4", self.tmp / "none" / "root.sqlite")
        report = self.send("Friday", self.songs[0], self.tmp / "gone.mp3")
        crate = self.main / "Subcrates" / "Cloud9Music%%Friday.crate"
        self.assertEqual(serato.crate_tracks(crate.read_bytes()), [str(self.songs[0]).lstrip("/")])
        self.assertEqual((report["missing"], report["note"]), (["Gone"], ""))
        self.assertIn("isn't on this Mac", report["skipped"][0]["why"])
        self.assertEqual(self.root.read_bytes(), self.before)
        self.assertFalse((self.data / "sync").exists())
        self.assertEqual(serato.undo(self.data)["undone"], "Cloud9Music › Friday")
        self.assertFalse(crate.exists())
        self.old_files = self.files(self.main)


class Route(Serato4Case):
    def setUp(self):
        super().setUp()
        self.patch("app.DATA_DIR", self.data)
        self.client = app.app.test_client()

    def test_downloads_are_sent_by_their_own_paths_and_undone(self):
        body = {"name": "Friday", "paths": [str(s) for s in self.songs]}
        answer = self.client.post("/api/serato/crate", json=body)
        self.assertEqual((answer.status_code, answer.get_json()["songs"]), (200, 3))
        self.assertEqual(self.crate("Friday"), body["paths"])
        self.assertEqual(self.files(self.tmp / "music"), self.music)
        self.assertEqual(self.client.post("/api/serato/undo", json={}).status_code, 200)
        self.assertEqual(self.root.read_bytes(), self.before)

    def test_a_set_without_a_name_is_refused(self):
        answer = self.client.post("/api/serato/crate", json={"name": "  ", "paths": [str(self.songs[0])]})
        self.assertEqual(answer.status_code, 409)
        self.assertIn("name", answer.get_json()["error"])


if __name__ == "__main__":
    unittest.main()
