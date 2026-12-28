"""libsync.engine: reviewing and writing a sync, from rekordbox, files, lists and Serato DJ.

Run: .venv/bin/python -m unittest tests.test_libsync_engine
"""
import base64
import errno
import json
import os
import sqlite3
import stat
import struct
import sys
import unittest
import unittest.mock
import xml.etree.ElementTree as ET
from contextlib import closing
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from libsync import engine as module  # noqa: E402
from libsync import safety, sources  # noqa: E402
from libsync.engine import Engine, Settings  # noqa: E402
from libsync.model import Cue, Library, Playlist, Track  # noqa: E402
from libsync.playlist_files import read_playlist_file  # noqa: E402
from libsync.safety import (CratesChanged, SyncError, atomic_json, destination_lock, digest,  # noqa: E402
                            file_stamp, fingerprint)
from libsync.serato_export import append_markers  # noqa: E402
from libsync.serato_library import ownership_identity  # noqa: E402
from libsync.sources import FileSource, ListSource  # noqa: E402
from libsync.tags import (beatgrid, build_tags, cue_entries, encode_markers, read_tags, tempo_map,  # noqa: E402
                          write_tags)
from libsync.xml_export import make_library_export  # noqa: E402
from tests.libsync_helpers import FOLDER_BARRIERS, SONG_BARRIERS, SyncCase, barrier, make_wav, pcm  # noqa: E402

TODAY = f'Rekordbox Sync · {date.today().isoformat()}'
STEADY = [(0.25 + index / 2, index % 4 + 1, 120.0) for index in range(16)]


def variable_beats():
    result, time = [], .137
    for index in range(40):
        bpm = [120., 100., 133., 90.][index // 10]
        result.append((round(time, 3), index % 4 + 1, bpm))
        time += 60 / bpm
    return result


def grid_segments(payload):
    count, = struct.unpack_from('>I', payload, 2)
    result, beat = [], 0
    for index in range(count):
        time, = struct.unpack_from('>f', payload, 6 + 8 * index)
        if index + 1 < count:
            distance, end = struct.unpack_from('>If', payload, 10 + 8 * index)
            bpm = 60 * distance / (end - time)
        else:
            distance, (bpm,) = 0, struct.unpack_from('>f', payload, 10 + 8 * index)
        result.append((time, beat, bpm))
        beat += distance
    return result


def beat_at(segments, beat):
    segment = next((item for item in reversed(segments) if item[1] <= beat), segments[0])
    return segment[0] + (beat - segment[1]) * 60 / segment[2]


class Review(SyncCase):
    def test_the_review_writes_nothing_and_names_what_it_will_do(self):
        report = self.engine().preview(self.settings, None)
        self.assertEqual(report['status'], 'ready')
        self.assertEqual(report['destination_folder'], TODAY)
        self.assertEqual(report['summary']['tracks_added'], 3)
        self.assertEqual(self.root.read_bytes(), self.before)

    def test_selected_playlists_send_only_their_own_songs(self):
        self.add_playlist('f', 'Folder', folder=True)
        self.add_playlist('q', 'Other', ['3'], parent='f')
        engine = self.engine()
        report = engine.preview(self.settings, ['f'])
        self.assertEqual([p['id'] for p in report['playlists']], ['f', 'q'])
        self.assertEqual((report['summary']['playlists'], report['summary']['folders']), (1, 1))
        self.assertEqual({p['id'] for p in report['choices']}, {'p', 'f', 'q'})
        self.assertEqual(report['summary']['source_tracks'], 1)
        engine.apply(report['id'], tags=True)
        self.assertEqual(self.crate('Other'), [str(self.songs[2])])
        with self.assertRaisesRegex(SyncError, 'current library'):
            engine.preview(self.settings, ['gone'])
        with self.assertRaisesRegex(SyncError, 'at least one'):
            engine.preview(self.settings, [])

    def test_all_tracks_adds_songs_that_are_in_no_playlist(self):
        engine = self.engine()
        self.assertEqual(engine.preview(self.settings, ['p'], all_tracks=True)['summary']['available_tracks'], 3)
        self.assertEqual(engine.preview(self.settings, ['p'])['summary']['available_tracks'], 2)
        self.sync(engine, ['p'], all_tracks=False)
        self.assertNotIn('All Tracks', self.crate_names())
        self.assertEqual(self.serato('select count(*) from asset'), [(2,)])

    def test_syncing_one_playlist_leaves_all_tracks_alone(self):
        engine = self.engine()
        self.sync(engine)
        songs = sorted(map(str, self.songs))
        self.assertEqual(sorted(self.crate('All Tracks')), songs)
        self.add_playlist('q', 'Other', ['3'])
        report = self.sync(engine, ['q'])
        self.assertIs(report['all_tracks'], False)
        self.assertEqual(self.crate('Other'), [str(self.songs[2])])
        self.assertEqual(sorted(self.crate('All Tracks')), songs)
        self.assertIs(engine.preview(self.settings, None)['all_tracks'], True)

    def test_all_tracks_with_no_usable_song_never_empties_an_earlier_crate(self):
        engine = self.engine()
        self.sync(engine)
        before = self.root.read_bytes()
        for song in self.songs:
            song.unlink()
        with self.assertRaisesRegex(SyncError, 'nothing to sync'):
            engine.preview(self.settings, [], all_tracks=True)
        self.assertEqual(self.root.read_bytes(), before)

    def test_a_review_with_no_usable_song_is_never_written(self):
        engine = self.engine()
        self.sync(engine)
        before = self.root.read_bytes()
        for song in self.songs:
            song.unlink()
        for selected, options in ((None, {}), (None, {'all_tracks': True}), (['p'], {})):
            with self.subTest(selected=selected, options=options):
                report = engine.preview(self.settings, selected, **options)
                self.assertEqual(report['summary']['available_tracks'], 0)
                for tags in (True, False):
                    with self.assertRaisesRegex(SyncError, "None of these songs are on this Mac"):
                        engine.apply(report['id'], tags=tags)
        for selected in ([], ['p']):
            with self.assertRaisesRegex(SyncError, "None of these songs are on this Mac"):
                engine.preview(self.settings, selected, all_tracks=True)
        self.assertEqual(self.root.read_bytes(), before)

    def test_a_playlist_with_no_usable_song_keeps_its_crate(self):
        self.add_playlist('q', 'Other', ['3'])
        engine = self.engine()
        self.sync(engine)
        kept = self.serato("select * from container where name='Set'")
        self.rekordbox("update djmdPlaylist set Name='Renamed' where ID='p'")
        for song in self.songs[:2]:
            song.unlink()
        report = self.sync(engine)
        listed, = [w for w in report['warnings'] if w['code'] == 'kept_crate']
        self.assertIn('“Renamed”', listed['message'])
        self.assertEqual(self.serato("select * from container where name='Set'"), kept)
        self.assertEqual(self.crate('Set'), [str(song) for song in self.songs[:2]])
        self.assertEqual(self.crate('Other'), [str(self.songs[2])])
        self.assertEqual(engine.preview(self.settings, None)['summary']['crates_updated'], 0)
        make_wav(self.songs[1])
        self.assertNotIn('kept_crate', self.sync(engine)['warning_counts'])
        self.assertEqual(self.crate('Renamed'), [str(self.songs[1])])

    def test_a_playlist_emptied_by_the_dj_still_empties_its_crate(self):
        engine = self.engine()
        self.sync(engine)
        self.rekordbox("delete from djmdSongPlaylist where PlaylistID='p'")
        self.assertNotIn('kept_crate', self.sync(engine)['warning_counts'])
        self.assertEqual(self.crate('Set'), [])

    def test_a_song_that_cannot_be_written_is_listed_and_the_rest_is_synced(self):
        song = self.add_song('4', 'alone')
        places = [str(self.songs[0]), str(self.songs[1]), str(song)]
        self.rekordbox("insert into djmdSongPlaylist values('p','4',3)")
        for ident in ('1', '4'):
            self.add_cue(ident)
        self.add_grid('4', [(.25 + index / 2, index % 4 + 1, 120.) for index in range(8)])
        mine, _ = build_tags(Track('x', '', cues=[Cue(900, slot=2, label='Mine')]), {})
        write_tags(song, mine)
        original, plain, empty = song.read_bytes(), self.songs[0].read_bytes(), self.root.read_bytes()
        for target, commands in ((song, SONG_BARRIERS), (song.parent, FOLDER_BARRIERS)):
            for command in commands:
                with self.subTest(target=target.name, command=command):
                    self.songs[0].write_bytes(plain)
                    self.root.write_bytes(empty)
                    (self.state / 'ownership.json').unlink(missing_ok=True)
                    with barrier(target, command):
                        engine = self.engine()
                        quiet = engine.preview(self.settings, None, tags=False)
                        self.assertNotIn('not_writable', quiet['warning_counts'])
                        report = self.sync(engine)
                    listed, = [w for w in report['warnings'] if w['code'] == 'not_writable']
                    self.assertEqual((listed['track'], listed['path']), ('4', str(song)))
                    self.assertRegex(listed['message'], 'In Finder, .*then check again')
                    self.assertIn(str(target if 'uchg' in command else song), listed['message'])
                    summary = report['summary']
                    self.assertEqual([summary[key] for key in ('cue_files', 'cues_replaced', 'tag_files',
                                                               'grid_updates', 'available_tracks')], [1, 0, 1, 0, 4])
                    self.assertEqual(report['tag_paths'], [str(self.songs[0])])
                    self.assertEqual(self.crate('Set'), places)
                    self.assertEqual(song.read_bytes(), original)
                    self.assertEqual(len(cue_entries(read_tags(self.songs[0]))), 1)
        again = self.engine().preview(self.settings, None)
        self.assertEqual(again['tag_paths'], [str(song)])
        self.assertNotIn('not_writable', again['warning_counts'])

    def test_a_song_that_needs_no_write_is_not_checked(self):
        with barrier(self.songs[0], ['chmod', '444']):
            self.assertNotIn('not_writable', self.engine().preview(self.settings, None)['warning_counts'])

    def test_all_songs_cloud_only_gives_an_empty_review(self):
        self.add_cue()
        self.put_in_cloud(*self.songs)
        report = self.engine().preview(self.settings, ['p'])
        self.assertEqual(report['summary']['available_tracks'], 0)
        self.assertEqual(report['summary']['tag_files'], 0)
        self.assertEqual(report['warning_counts']['cloud_placeholder'], 2)
        self.assertTrue(all(w['message'].startswith('In the cloud, not on this Mac')
                            for w in report['warnings'] if w['code'] == 'cloud_placeholder'))

    def test_everything_cloud_only_gives_an_empty_review_too(self):
        self.put_in_cloud(*self.songs)
        self.assertEqual(self.engine().preview(self.settings, None)['summary']['available_tracks'], 0)

    def test_a_song_that_moves_to_the_cloud_keeps_its_place(self):
        engine = self.engine()
        self.sync(engine)
        self.add_cue()
        self.rekordbox("update djmdContent set Title='New'")
        self.put_in_cloud(self.songs[0])
        report = self.sync(engine)
        self.assertEqual(self.crate('Set'), [str(song) for song in self.songs[:2]])
        self.assertIn(str(self.songs[0]), self.crate('All Tracks'))
        self.assertEqual(self.serato('select name from asset order by id'), [('one',), ('New',), ('New',)])
        self.assertEqual((report['summary']['available_tracks'], report['summary']['tag_files']), (2, 0))
        listed, = [w for w in report['warnings'] if w['code'] == 'cloud_placeholder']
        self.assertEqual(listed['message'], 'In the cloud, not on this Mac. This song keeps its place in Serato DJ, '
                         'but its details and cues were not updated. Download the file to this Mac, then check again: '
                         + str(self.songs[0]))

    def test_a_missing_song_is_reported_once(self):
        self.songs[0].unlink()
        report = self.engine().preview(self.settings, None)
        self.assertEqual(report['warning_counts']['missing_file'], 1)
        self.assertEqual(report['summary']['sources']['missing'], 1)
        self.assertEqual(report['summary']['sources']['local'], 2)

    def test_a_file_that_cannot_hold_cues_keeps_its_bpm_and_warns_only_about_real_cues(self):
        song = self.tmp / 'music' / 'four.ogg'
        song.write_bytes(b'not opened')
        self.rekordbox('insert into djmdContent values(?,?,?,null,12650,null)', '4', str(song), 'four')
        report = self.sync(self.engine())
        self.assertEqual(self.serato("select bpm from asset where file_name='four.ogg'"), [(126.5,)])
        self.assertNotIn('unsupported_tags', report['warning_counts'])
        self.add_cue('4')
        report = self.engine().preview(self.settings, None)
        listed, = [w for w in report['warnings'] if w['code'] == 'unsupported_tags']
        self.assertEqual((listed['track'], listed['message']),
                         ('4', f"Cloud9Music can't write cues to this kind of file: {song}"))
        report = self.engine().preview(self.settings, None, tags=False)
        self.assertNotIn('unsupported_tags', report['warning_counts'])

    def test_a_song_changing_during_the_check_stops_it(self):
        real = module.build_tags

        def build(track, *args, **kwargs):
            if track.path == str(self.songs[1]):
                write_tags(self.songs[1], {'Serato BeatGrid': beatgrid(STEADY)})
            return real(track, *args, **kwargs)

        self.patch('libsync.engine.build_tags', build)
        with self.assertRaisesRegex(SyncError, 'This song changed during the check: .*two.wav'):
            self.engine().preview(self.settings, None)
        self.assertEqual(self.root.read_bytes(), self.before)

    def test_unknown_tags_are_reported_and_kept(self):
        self.add_cue()
        write_tags(self.songs[0], {'Serato Markers2': b'unknown'})
        report = self.engine().preview(self.settings, None)
        self.assertEqual(report['summary']['tag_files'], 0)
        self.assertEqual(report['warning_counts']['tag_read'], 1)

    def test_what_serato_has_no_place_for_names_the_songs(self):
        self.rekordbox("insert into djmdMyTag values('m','Mood','root',1),('w','Warm','m',0)")
        self.rekordbox("insert into djmdSongMyTag values('1','w')")
        self.rekordbox("insert into djmdArtist values('a','Artist')")
        self.rekordbox("update djmdContent set ArtistID='a' where ID='1'")
        engine = self.engine()
        report = engine.preview(self.settings, None)
        entry = {'field': 'my_tags', 'reason': 'Serato DJ has no My Tag field', 'count': 1, 'tracks': ['Artist - one']}
        self.assertIn(entry, report['not_transferred'])
        self.assertEqual(report['summary']['not_transferred'], len(report['not_transferred']))
        again = engine.preview(self.settings, None)
        self.assertEqual(again['not_transferred'], report['not_transferred'])
        self.assertEqual(engine.apply(again['id'], tags=True)['not_transferred'], report['not_transferred'])

    def test_cues_replaced_counts_only_files_that_had_cues(self):
        for song in ('1', '2', '3'):
            self.add_cue(song)
        tags, _ = build_tags(Track('x', '', cues=[Cue(900, slot=0)]), {})
        write_tags(self.songs[0], tags)
        write_tags(self.songs[1], {'Serato Markers_': tags['Serato Markers_']})
        write_tags(self.songs[2], {'Serato Markers2': encode_markers([('COLOR', b'\0\xff\xff\xff')])})
        engine = self.engine()
        report = engine.preview(self.settings, None)
        self.assertEqual((report['summary']['cue_files'], report['summary']['cues_replaced']), (3, 2))
        engine.apply(report['id'], tags=True)
        again = engine.preview(self.settings, None)
        self.assertEqual((again['summary']['cue_files'], again['summary']['cues_replaced']), (0, 0))

    def test_a_review_without_tags_plans_no_file_update(self):
        self.add_cue()
        report = self.sync(self.engine(), tags=False)
        self.assertEqual(report['summary']['tag_files'], 1)
        report = self.engine().preview(self.settings, None, tags=False)
        self.assertEqual((report['summary']['tag_files'], report['summary']['cue_files']), (0, 0))

    def test_stopping_the_check_leaves_everything_alone(self):
        engine = self.engine()

        def stop(*args, **kwargs):
            engine.request_stop()
            kwargs['check_cancel']()

        with unittest.mock.patch.object(module, 'read_library', stop):
            self.assertEqual(engine.preview(self.settings, None)['status'], 'cancelled')
        self.assertEqual(self.root.read_bytes(), self.before)
        self.assertEqual(list((self.state / 'jobs').iterdir()), [])
        self.assertEqual(engine.preview(self.settings, None)['status'], 'ready')

    def test_a_review_exists_only_once_its_inputs_are_saved(self):
        def interrupted(path, value):
            if Path(path).name == 'tags.json':
                raise OSError('interrupted')
            atomic_json(path, value)

        engine = self.engine()
        with unittest.mock.patch.object(module, 'atomic_json', interrupted), self.assertRaises(OSError):
            engine.preview(self.settings, None)
        self.assertEqual(list((self.state / 'jobs').iterdir()), [])

    def test_a_library_changing_during_the_check_can_be_read_but_not_written(self):
        real = module.read_library

        def read(*args, **kwargs):
            library = real(*args, **kwargs)
            self.rekordbox("update djmdContent set Title='New'")
            return library

        engine = self.engine()
        with unittest.mock.patch.object(module, 'read_library', read):
            report = engine.preview(self.settings, None)
        self.assertTrue(report['stale'])
        self.assertEqual(report['summary']['source_tracks'], 3)
        with self.assertRaisesRegex(SyncError, 'changed'):
            engine.apply(report['id'], tags=True)

    def test_the_library_path_is_resolved_through_an_alias(self):
        alias = self.tmp / 'chosen folder'
        alias.symlink_to(self.root.parent, target_is_directory=True)
        report = self.engine().preview(Settings(str(self.master), str(alias / 'root.sqlite')), None)
        self.assertEqual(report['settings']['serato'], str(self.root))

    def test_unusable_library_choices_say_what_to_do(self):
        engine = self.engine()
        for settings, message in ((Settings('', str(self.root)), 'Open rekordbox once'),
                                  (Settings(str(self.master), str(self.master)), 'root.sqlite'),
                                  (Settings(str(self.root), str(self.root)), 'different')):
            with self.subTest(message=message), self.assertRaisesRegex(SyncError, message):
                engine.preview(settings, None)
        self.root.write_bytes(b'not a database')
        with self.assertRaisesRegex(SyncError, 'Open Serato DJ, quit it'):
            engine.preview(self.settings, None)

    def test_missing_grids_identify_songs_with_the_same_name(self):
        other = self.tmp / 'music' / 'other' / 'one.wav'
        other.parent.mkdir()
        make_wav(other)
        self.rekordbox('insert into djmdContent values(?,?,?,null,0,null)', '4', str(other), 'one')
        report = self.engine().preview(self.settings, None)
        paths = {w['path'] for w in report['warnings'] if w['code'] == 'missing_grid'}
        self.assertEqual(paths, {str(path) for path in (*self.songs, other)})

    def test_state_files_are_private_to_the_user(self):
        self.state.mkdir(mode=0o755)
        self.add_cue()
        self.add_grid('1', STEADY)
        engine = self.engine()
        self.sync(engine)
        engine.export_xml(engine.preview_xml(self.settings, None)['id'])
        paths = [self.state, *self.state.rglob('*')]
        self.assertGreater(len(paths), 10)
        for path in paths:
            with self.subTest(path=path.relative_to(self.tmp)):
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o700 if path.is_dir() else 0o600)


class Apply(SyncCase):
    def test_apply_writes_the_crates_and_keeps_order_and_repeats(self):
        self.add_playlist('r', 'A B A', ['1', '2', '1'])
        engine = self.engine()
        report = self.sync(engine)
        self.assertEqual(self.crate('A B A'), [str(self.songs[i]) for i in (0, 1, 0)])
        self.assertEqual(self.crate_names()[0], TODAY)
        self.assertEqual(engine.status['message'], 'Synced. Open Serato DJ to see it.')
        self.assertEqual(engine.history()[0]['id'], report['id'])
        self.assertEqual((engine.history()[0]['source'], engine.history()[0]['status']), ('rekordbox', 'complete'))

    def test_a_song_changed_after_the_review_stops_the_sync(self):
        engine = self.engine()
        report = engine.preview(self.settings, None)
        self.songs[0].write_bytes(b'changed')
        with self.assertRaisesRegex(SyncError, 'changed since the review'):
            engine.apply(report['id'], tags=True)
        self.assertEqual(self.root.read_bytes(), self.before)

    def test_app_opened_after_the_review_writes_nothing(self):
        self.add_cue()
        engine = Engine(self.state, '1.2.3')
        report = engine.preview(self.settings, None)
        audio = self.songs[0].read_bytes()
        for apps, message in ((['rekordbox'], 'Quit rekordbox first, then try again.'),
                              (['Serato DJ Pro', 'rekordbox'],
                               'Quit Serato DJ Pro and rekordbox first, then try again.')):
            self.patch('libsync.safety.running_dj_apps', return_value=apps)
            with self.assertRaises(SyncError) as caught:
                engine.apply(report['id'], tags=True)
            self.assertEqual(str(caught.exception), message)
        self.assertEqual(self.root.read_bytes(), self.before)
        self.assertEqual(self.songs[0].read_bytes(), audio)
        self.assertEqual(engine.history(), [])
        self.patch('libsync.safety.running_dj_apps', return_value=[])
        self.assertEqual(engine.apply(report['id'], tags=True)['status'], 'complete')

    def test_a_review_expires_after_an_hour(self):
        engine = self.engine()
        report = engine.preview(self.settings, None)
        self.patch('libsync.engine.time.time', return_value=report['created'] + 3601)
        with self.assertRaisesRegex(SyncError, 'more than an hour old'):
            engine.apply(report['id'], tags=True)
        self.assertEqual(self.root.read_bytes(), self.before)

    def test_a_song_moved_to_the_cloud_after_the_review_is_not_opened(self):
        self.add_cue()
        engine = self.engine()
        report = engine.preview(self.settings, None)
        self.put_in_cloud(self.songs[0])
        with self.assertRaisesRegex(SyncError, 'in the cloud, not on this Mac'):
            engine.apply(report['id'], tags=True)
        self.assertEqual(self.root.read_bytes(), self.before)

    def test_a_changed_analysis_file_stops_the_sync(self):
        self.add_grid('1', variable_beats())
        engine = self.engine()
        report = engine.preview(self.settings, None)
        analysis = self.master.parent / 'share' / '1.DAT'
        analysis.write_bytes(analysis.read_bytes() + b'changed')
        with self.assertRaisesRegex(SyncError, 'beat grid changed'):
            engine.apply(report['id'], tags=True)
        self.assertEqual(self.root.read_bytes(), self.before)

    def test_apply_needs_every_saved_input(self):
        for name in ('tags.json', 'internal.json', 'before.sqlite', 'preview.json'):
            with self.subTest(name=name):
                engine = self.engine()
                report = engine.preview(self.settings, None)
                job = self.state / 'jobs' / report['id']
                (job / name).unlink()
                with self.assertRaisesRegex(SyncError, "damaged|doesn't exist"):
                    engine.apply(report['id'], tags=True)
                self.assertFalse((job / 'journal.json').exists())
        self.assertEqual(self.root.read_bytes(), self.before)

    def test_an_edited_plan_is_refused(self):
        engine = self.engine()
        for name in ('tags.json', 'internal.json', 'staged.sqlite'):
            with self.subTest(name=name):
                report = engine.preview(self.settings, None)
                with open(self.state / 'jobs' / report['id'] / name, 'ab') as handle:
                    handle.write(b' ')
                with self.assertRaises(SyncError):
                    engine.apply(report['id'], tags=True)
        self.assertEqual(self.root.read_bytes(), self.before)

    def test_a_review_is_used_once(self):
        engine = self.engine()
        report = self.sync(engine)
        with self.assertRaisesRegex(SyncError, 'already used'):
            engine.apply(report['id'], tags=True)
        with self.assertRaisesRegex(SyncError, 'Choose whether'):
            engine.apply(report['id'], tags='yes')

    def test_a_library_with_unsaved_changes_is_left_alone(self):
        with closing(sqlite3.connect(self.root)) as db:
            db.execute('pragma journal_mode=wal')
            db.execute('pragma wal_autocheckpoint=0')
            db.execute('update space set revision=5')
            db.commit()
            engine = self.engine()
            report = engine.preview(self.settings, None)
            before = fingerprint(self.root)
            with self.assertRaisesRegex(SyncError, "hasn't finished saving"):
                engine.apply(report['id'], tags=True)
            self.assertEqual(fingerprint(self.root), before)

    def test_an_invalid_id_does_not_hold_the_lock(self):
        engine = self.engine()
        for action in (lambda: engine.apply('invalid', tags=True), lambda: engine.restore('../..'),
                       lambda: engine.export_xml(None)):
            with self.assertRaisesRegex(SyncError, "doesn't exist"):
                action()
        self.assertTrue(engine.lock.acquire(False))
        engine.lock.release()

    def test_two_engines_never_run_at_once(self):
        first, second = self.engine(), self.engine()
        self.assertTrue(first.lock.acquire(False))
        try:
            with self.assertRaisesRegex(SyncError, 'Another sync is running'):
                second.preview(self.settings, None)
        finally:
            first.lock.release()

    def test_another_writer_on_the_same_songs_is_waited_for(self):
        self.add_cue()
        engine = self.engine()
        report = engine.preview(self.settings, None)
        audio = self.songs[0].read_bytes()
        batch = safety.acquire_media_batch([str(self.songs[0])])
        try:
            with self.assertRaises(SyncError):
                engine.apply(report['id'], tags=True)
        finally:
            batch.release()
        self.assertEqual((self.root.read_bytes(), self.songs[0].read_bytes()), (self.before, audio))
        self.assertEqual(engine.history(), [])
        self.assertEqual(engine.apply(report['id'], tags=True)['status'], 'complete')

    def test_another_writer_on_the_same_library_is_waited_for(self):
        engine = self.engine()
        report = engine.preview(self.settings, None)
        lock = destination_lock(self.root)
        self.assertTrue(lock.acquire(False))
        try:
            with self.assertRaisesRegex(SyncError, 'Another app is writing'):
                engine.apply(report['id'], tags=True)
        finally:
            lock.release()
        self.assertEqual(self.root.read_bytes(), self.before)
        self.assertEqual(engine.apply(report['id'], tags=True)['status'], 'complete')

    def test_syncing_twice_adds_no_second_entry(self):
        self.add_cue()
        engine = self.engine()
        self.sync(engine)
        rows = self.serato('select id,portable_id from asset')
        members = self.serato('select id,container_id,space_asset_id from container_asset')
        audio = [file_stamp(song) for song in self.songs]
        report = self.sync(self.engine())
        self.assertEqual((report['summary']['tracks_added'], report['summary']['crates_added'],
                          report['summary']['memberships_changed'], report['summary']['tag_files']), (0, 0, 0, 0))
        self.assertEqual([file_stamp(song) for song in self.songs], audio)
        self.assertEqual(self.serato('select id,portable_id from asset'), rows)
        self.assertEqual(self.serato('select id,container_id,space_asset_id from container_asset'), members)
        library, syncs = fingerprint(self.root), len(engine.history())
        self.sync(engine)
        self.assertEqual(engine.status['message'], 'Nothing has changed since the last sync.')
        self.assertEqual((fingerprint(self.root), len(engine.history())), (library, syncs))

    def test_a_repeat_check_reuses_tags_it_has_already_read(self):
        reads = self.patch('libsync.engine.read_tags', side_effect=module.read_tags)
        self.sync(self.engine())
        self.assertEqual(reads.call_count, 3)
        self.engine().preview(self.settings, None)
        self.assertEqual(reads.call_count, 3)
        info = self.songs[0].stat()
        os.utime(self.songs[0], ns=(info.st_atime_ns, info.st_mtime_ns + 10**9))
        self.engine().preview(self.settings, None)
        self.assertEqual(reads.call_count, 4)

    def test_a_tag_only_sync_leaves_the_serato_library_file_in_place(self):
        engine = self.engine()
        self.sync(engine)
        library = fingerprint(self.root)
        self.add_cue()
        report = self.sync(engine)
        self.assertEqual(report['summary']['tag_files'], 1)
        self.assertEqual(fingerprint(self.root), library)
        self.assertIn('Serato Markers2', read_tags(self.songs[0]))
        engine.restore(report['id'])
        self.assertEqual(fingerprint(self.root), library)
        self.assertEqual(read_tags(self.songs[0]), {})

    def test_without_tags_no_music_file_changes(self):
        self.add_cue()
        self.add_grid('1', variable_beats())
        engine = self.engine()
        before = [(digest(song), song.stat().st_mtime_ns) for song in self.songs]
        report = engine.preview(self.settings, None)
        self.assertEqual(report['summary']['grid_updates'], 1)
        result = engine.apply(report['id'], tags=False)
        self.assertEqual((result['summary']['skipped_tag_files'], result['summary']['cue_files'],
                          result['summary']['grid_updates']), (1, 0, 0))
        self.assertIn('your music files are unchanged', result['message'])
        repeat = engine.preview(self.settings, None)
        self.assertIn('unchanged', engine.apply(repeat['id'], tags=False)['message'])
        engine.restore(report['id'])
        self.assertEqual([(digest(song), song.stat().st_mtime_ns) for song in self.songs], before)
        self.assertEqual(self.serato('select count(*) from asset'), [(0,)])

    def test_matching_tags_are_not_rewritten(self):
        self.add_cue(label='Existing')
        self.add_grid('1', STEADY)
        wanted, _ = build_tags(Track('1', '', cues=[Cue(100, slot=0, label='Existing')], beats=STEADY), {})
        write_tags(self.songs[0], wanted)
        before = digest(self.songs[0]), self.songs[0].stat().st_mtime_ns
        report = self.sync(self.engine())
        self.assertEqual(report['summary']['tag_files'], 0)
        self.assertEqual((digest(self.songs[0]), self.songs[0].stat().st_mtime_ns), before)

    def test_a_variable_grid_is_written_and_the_file_size_follows(self):
        beats = variable_beats()
        self.add_grid('1', beats)
        audio = pcm(self.songs[0])
        report = self.sync(self.engine())
        self.assertEqual(report['summary']['grid_updates'], 1)
        segments = grid_segments(read_tags(self.songs[0])['Serato BeatGrid'])
        for index, (time, _, _) in enumerate(beats):
            self.assertAlmostEqual(beat_at(segments, index), time, delta=.002)
        self.assertEqual(pcm(self.songs[0]), audio)
        self.assertEqual(self.serato("select file_size,is_beatgrid_locked from asset where file_name='one.wav'"),
                         [(self.songs[0].stat().st_size, 0)])

    def test_a_full_disk_during_a_review_or_an_export_is_named(self):
        full = OSError(errno.ENOSPC, 'No space left on device', '/private/x/before.sqlite')
        no_room = sqlite3.OperationalError('database or disk is full')
        no_room.sqlite_errorcode = sqlite3.SQLITE_FULL
        engine, source = self.engine(), ListSource('Set', [{'path': str(self.songs[0])}])
        ready = engine.preview_xml(self.settings, None, source=self.playlist_file())['id']
        out = self.tmp / 'lists'
        steps = (('snapshot', lambda: engine.preview(self.settings, None)),
                 ('stage_library', lambda: engine.preview(self.settings, None)),
                 ('validate', lambda: engine.preview(self.settings, None)),
                 ('snapshot', lambda: engine.preview_xml(self.settings, None)),
                 ('atomic_json', lambda: engine.export_xml(ready)),
                 ('read_library', lambda: engine.export_m3u(self.settings, None, out, source='rekordbox')),
                 ('snapshot', lambda: engine.catalog(self.settings, 'serato')))
        for error in (full, no_room):
            for name, step in steps:
                with self.subTest(step=name, error=type(error).__name__), \
                        unittest.mock.patch.object(module, name, side_effect=error):
                    with self.assertRaisesRegex(SyncError, "^This Mac's disk is full. Free some space on it, then try"):
                        step()
        with unittest.mock.patch('libsync.m3u_export.new_file', side_effect=full):
            with self.assertRaisesRegex(SyncError, "^This Mac's disk is full. Free some space on it, then try"):
                engine.export_m3u(self.settings, None, out, source=source)
            self.assertRegex(engine.status['message'], "^This Mac's disk is full")

    def playlist_file(self):
        path = self.tmp / 'set.m3u8'
        path.write_text(f'#EXTM3U\n{self.songs[0]}\n')
        return FileSource(path)

    def make_smart(self, prop):
        columns = {row[1] for row in self.rekordbox_rows('pragma table_info(djmdPlaylist)')}
        if 'SmartList' not in columns:
            self.rekordbox('alter table djmdPlaylist add column SmartList text')
            self.rekordbox("insert into djmdPlaylist(ID,ParentID,Name,Attribute,Seq) values('s','root','Peak',4,2)")
        self.rekordbox("update djmdPlaylist set SmartList=? where ID='s'",
                       f'<NODE LogicalOperator="1"><CONDITION PropertyName="{prop}" Operator="1" '
                       'ValueLeft="one"/></NODE>')

    def rekordbox_rows(self, sql):
        with closing(sqlite3.connect(self.master)) as db:
            return db.execute(sql).fetchall()

    def test_an_intelligent_playlist_that_is_not_supported_is_skipped_by_name(self):
        self.make_smart('mixName')
        report = self.sync(self.engine())
        self.assertEqual(self.crate_names(), [TODAY, 'All Tracks', 'Set'])
        self.assertEqual([p['name'] for p in report['playlists'] if p['id'] == 's'], [])
        warning, = (w for w in report['warnings'] if w['code'] == 'smart_unsupported')
        self.assertIn('“Peak”', warning['message'])

    def test_an_intelligent_playlist_no_longer_supported_keeps_its_crate(self):
        self.make_smart('name')
        engine = self.engine()
        self.sync(engine)
        self.assertEqual(self.crate('Peak'), [str(self.songs[0])])
        self.make_smart('mixName')
        for selected in (None, ['p', 's']):
            with self.subTest(selected=selected):
                report = self.sync(engine, selected) if selected is None else engine.preview(self.settings, selected)
                self.assertEqual(self.crate('Peak'), [str(self.songs[0])])
                self.assertEqual(report['warning_counts'].get('smart_unsupported'), 1)
                self.assertNotIn('removed_playlist', report['warning_counts'])
        self.make_smart('name')
        self.sync(engine)
        self.assertEqual(self.crate_names().count('Peak'), 1)

    def test_only_unsupported_intelligent_playlists_is_an_error_that_names_one(self):
        self.make_smart('mixName')
        engine = self.engine()
        for step in (lambda: engine.preview(self.settings, ['s']),
                     lambda: engine.export_m3u(self.settings, ['s'], self.tmp / 'lists', source='rekordbox')):
            with self.assertRaisesRegex(SyncError, '“Peak”'):
                step()

    def test_a_playlist_file_export_leaves_out_an_unsupported_one_and_names_it(self):
        self.make_smart('mixName')
        report = self.engine().export_m3u(self.settings, None, self.tmp / 'lists', source='rekordbox')
        self.assertEqual([path.name for path in (self.tmp / 'lists').iterdir()], ['Set.m3u8'])
        self.assertIn('“Peak”', report['warnings'][0]['message'])

    def test_a_locked_grid_with_no_bpm_in_serato_gets_one(self):
        lock = {'Serato Markers2': encode_markers([('BPMLOCK', b'\1')])}
        steady = {'Serato BeatGrid': beatgrid([(2., 1, 122.)])}
        variable = {'Serato BeatGrid': beatgrid(variable_beats())}
        native = {'Serato Tempo Map': tempo_map(2., 121.53)}
        cases = ((lock | steady, 122), (lock | variable, 128), (lock | native, 121.53), (lock, 128))
        for number, (tags, expected) in enumerate(cases):
            for known in (False, True):
                with self.subTest(case=number, known=known):
                    self.tearDown()
                    self.setUp()
                    write_tags(self.songs[0], tags)
                    if known:
                        self.serato("insert into asset(id,revision,portable_id,type,name) values(1,1,?,'audio','Mine')",
                                    str(self.songs[0])[1:])
                        song = {'path': str(self.songs[0]), 'title': 'App', 'bpm': 128}
                        self.sync(self.engine(), source=ListSource('Friday', [song]))
                    self.sync(self.engine())
                    self.assertEqual(self.serato('select bpm from asset where portable_id=?', str(self.songs[0])[1:]),
                                     [(expected,)])

    def test_a_send_without_details_fills_in_only_a_missing_bpm(self):
        write_tags(self.songs[0], {'Serato Markers2': encode_markers([('BPMLOCK', b'\1')])})
        self.serato("insert into asset(id,revision,portable_id,type,name) values(1,1,?,'audio','Mine')",
                    str(self.songs[0])[1:])
        source = ListSource('Friday', [{'path': str(self.songs[0]), 'title': 'App', 'genre': 'House', 'bpm': 128}])
        source.has_details = False
        self.sync(self.engine(), source=source, tags=False)
        self.assertEqual(self.serato('select name,genre,bpm from asset'), [('Mine', '', 128)])

    def test_a_locked_serato_grid_and_its_bpm_are_kept(self):
        for locked_in_library in (False, True):
            for tags in (False, True):
                with self.subTest(locked_in_library=locked_in_library, tags=tags):
                    self.tearDown()
                    self.setUp()
                    self.add_grid('1', variable_beats())
                    self.serato("insert into asset(id,revision,portable_id,type,bpm,is_beatgrid_locked)"
                                " values(1,1,?,'audio',122,?)", str(self.songs[0])[1:], int(locked_in_library))
                    prior = {'Serato BeatGrid': beatgrid([(2., 1, 122.)])}
                    if not locked_in_library:
                        prior['Serato Markers2'] = encode_markers([('COLOR', b'\0\xff\xff\xff'), ('BPMLOCK', b'\1')])
                    write_tags(self.songs[0], prior)
                    report = self.sync(self.engine(), tags=tags)
                    self.assertEqual(report['summary']['locked_grids_skipped'], 1)
                    self.assertEqual(read_tags(self.songs[0]), prior)
                    self.assertEqual(self.serato('select bpm from asset where id=1'), [(122,)])

    def test_empty_source_values_keep_what_serato_has(self):
        self.serato("insert into asset(id,revision,portable_id,file_name,type,name,artist,genre,bpm)"
                    " values(1,1,?,'one.wav','audio','Old','Someone','House',128)", str(self.songs[0])[1:])
        self.rekordbox("update djmdContent set BPM=0 where ID='1'")
        self.sync(self.engine())
        self.assertEqual(self.serato('select name,artist,genre,bpm from asset where id=1'),
                         [('one', 'Someone', 'House', 128)])

    def test_each_rekordbox_library_owns_its_own_crates(self):
        engine = self.engine()
        first = self.sync(engine)
        other = self.tmp / 'rekordbox' / 'other.db'
        other.write_bytes(self.master.read_bytes())
        second = engine.preview(Settings(str(other), str(self.root)), None)
        self.assertGreater(second['summary']['crates_added'], 0)
        self.assertEqual(second['destination_folder'], TODAY + ' (2)')
        engine.apply(second['id'], tags=True)
        third = self.engine().preview(self.settings, None)
        self.assertEqual(third['summary']['crates_added'], 0)
        self.assertEqual(third['destination_folder'], first['destination_folder'])

    def test_new_crates_leave_the_earlier_ones(self):
        engine = self.engine()
        first = self.sync(engine)
        second = self.sync(engine, ['p'], destination_mode='new')
        self.assertEqual(second['destination_folder'], TODAY + ' (2)')
        self.assertEqual(engine.preview(self.settings, None)['destination_folder'], second['destination_folder'])
        self.assertEqual(self.crate_names().count('Set'), 2)
        self.serato('update container set name=? where name=?', 'Renamed copy', first['destination_folder'])
        self.assertEqual(engine.catalog(self.settings, 'serato'), [])

    def test_a_synced_crate_edited_in_serato_is_never_overwritten(self):
        engine = self.engine()
        self.sync(engine)
        self.serato("update container set name='Mine' where name='Set'")
        kept = self.serato('select * from container order by id')
        with self.assertRaises(CratesChanged) as caught:
            engine.preview(self.settings, None)
        self.assertEqual(str(caught.exception),
                         'Crates that Cloud9Music made in Serato DJ were changed or removed since the last sync, so '
                         'nothing was written. Sync to new crates instead. The ones you have now stay as they are.')
        self.sync(engine, destination_mode='new')
        self.assertEqual(self.serato('select * from container order by id')[:len(kept)], kept)
        self.assertEqual(engine.preview(self.settings, None)['summary']['crates_added'], 0)

    def test_a_damaged_ownership_file_is_explained_and_no_crate_is_overwritten(self):
        for damage in (b'{"forward:', b'\xff', b'[]', b'{"forward:x": []}'):
            for sent in (False, True):
                with self.subTest(damage=damage, sent=sent):
                    self.tearDown()
                    self.setUp()
                    engine = self.engine()
                    source = ListSource('Friday', [{'path': str(self.songs[0])}]) if sent else None
                    first = self.sync(engine, source=source)
                    owned = self.state / 'ownership.json'
                    owned.write_bytes(damage)
                    kept = self.serato('select * from container where type=1 order by id')
                    members = self.serato('select * from container_asset order by id')
                    engine.catalog(self.settings, 'serato')
                    for report in (engine.preview_xml(self.settings, None),
                                   engine.preview(self.settings, None, source=source)):
                        listed, = [w for w in report['warnings'] if w['code'] == 'ownership_damaged']
                        self.assertIn('stay as they are', listed['message'])
                    engine.apply(report['id'], tags=True)
                    self.assertEqual(report['destination_folder'], first['destination_folder'] + ' (2)')
                    self.assertEqual(self.serato('select * from container where type=1 order by id')[:len(kept)], kept)
                    self.assertEqual(self.serato('select * from container_asset order by id')[:len(members)], members)
                    self.assertEqual(len(json.loads(owned.read_text())), 1)
                    again = engine.preview(self.settings, None, source=source)
                    self.assertEqual(again['summary']['crates_added'], 0)
                    self.assertNotIn('ownership_damaged', again['warning_counts'])

    def damaged_ownership(self, source):
        """Files of the right outer shape, each with one thing wrong inside, made from a good one."""
        path = self.state / 'ownership.json'
        good = json.loads(path.read_text())
        (key, _), = good.items()
        changes = {
            'no identity': lambda state: state.pop('identity'),
            'no containers': lambda state: state['identity'].pop('containers'),
            'no lineage': lambda state: state['identity'].pop('lineage'),
            'no playlists': lambda state: state.pop('playlists'),
            'playlists list': lambda state: state.update(playlists=[1]),
            'text id': lambda state: state.update(root_id='1'),
            'huge id': lambda state: state.update(root_id=2 ** 70),
            'unknown id': lambda state: state['playlists'].update(more=999),
            'archive number': lambda state: state.update(archived_root_ids=5),
            'containers list': lambda state: state['identity'].update(containers=[]),
            'crate text': lambda state: state['identity']['containers'].update({str(state['root_id']): 'x'}),
            'lineage text': lambda state: state['identity'].update(lineage='ab'),
            'row text': lambda state: state['identity']['containers'][str(state['root_id'])].update(row='abcdef'),
            'short row': lambda state: state['identity']['containers'][str(state['root_id'])].update(row=[]),
            'nested row': lambda state: state['identity']['containers'][str(state['root_id'])].update(row=[[]] * 6),
            'no members': lambda state: state['identity']['containers'][str(state['root_id'])].pop('members')}
        if source:
            changes['no root'] = lambda state: (state['identity']['containers'].pop(str(state.pop('root_id'))))
        for name, change in changes.items():
            owned = json.loads(json.dumps(good))
            change(owned[key])
            yield name, json.dumps(owned)
        if not source:
            for name in ('forward:', 'forward:{', 'forward:[]', 'forward:["a"]', 'forward:[1, 2]', 'forward:7'):
                yield name, json.dumps({name: good[key]})

    def test_wrong_contents_in_the_ownership_file_count_as_damage_everywhere(self):
        for source in (None, 'list'):
            self.tearDown()
            self.setUp()
            engine = self.engine()
            source = source and ListSource('Friday', [{'path': str(self.songs[0])}])
            first = self.sync(engine, source=source)
            synced, owned = self.root.read_bytes(), self.state / 'ownership.json'
            kept = self.serato('select * from container where type=1 order by id')
            members = self.serato('select * from container_asset order by id')
            for number, (name, damage) in enumerate(self.damaged_ownership(source)):
                with self.subTest(sent=bool(source), damage=name):
                    self.root.write_bytes(synced)
                    owned.write_text(damage)
                    self.assertEqual(bool(engine.catalog(self.settings, 'serato')), bool(source))
                    engine.export_m3u(self.settings, None, self.tmp / f'm3u {bool(source)} {number}', source='serato')
                    for report in (engine.preview_xml(self.settings, None),
                                   engine.preview(self.settings, None, source=source)):
                        self.assertEqual(report['warning_counts'].get('ownership_damaged'), 1)
                    engine.apply(report['id'], tags=True)
                    self.assertEqual(report['destination_folder'], first['destination_folder'] + ' (2)')
                    self.assertEqual(self.serato('select * from container where type=1 order by id')[:len(kept)], kept)
                    self.assertEqual(self.serato('select * from container_asset order by id')[:len(members)], members)
                    self.assertEqual(len(json.loads(owned.read_text())), 1)
                    self.assertNotIn('ownership_damaged', engine.preview_xml(self.settings, None)['warning_counts'])
                    owned.write_text(damage)
                    engine.restore(report['id'])
                    self.assertEqual(json.loads(owned.read_text()), {})

    def test_a_damaged_ownership_file_does_not_block_undo(self):
        engine = self.engine()
        report = self.sync(engine)
        (self.state / 'ownership.json').write_bytes(b'{')
        engine.restore(report['id'])
        self.assertEqual(self.root.read_bytes(), self.before)


class Sends(SyncCase):
    """Files and lists go under one "Cloud9Music" crate."""
    def list_source(self, name, *songs, **details):
        return ListSource(name, [{'path': str(song), 'title': song.stem, **details} for song in songs])

    def test_each_send_adds_to_one_crate_and_keeps_the_others(self):
        engine = self.engine()
        self.sync(engine, source=self.list_source('Friday', *self.songs[:2]), all_tracks=False)
        self.sync(engine, source=self.list_source('Saturday', self.songs[2], self.songs[2]), all_tracks=False)
        self.assertEqual(self.crate_names(), ['Cloud9Music', 'Friday', 'Saturday'])
        self.assertEqual(self.crate('Friday'), [str(song) for song in self.songs[:2]])
        self.assertEqual(self.crate('Saturday'), [str(self.songs[2])] * 2)
        report = self.sync(engine, source=self.list_source('Friday', self.songs[2]))
        self.assertEqual(self.crate('Friday'), [str(self.songs[2])])
        self.assertEqual(self.crate_names(), ['Cloud9Music', 'Friday', 'Saturday'])
        self.assertEqual((report['source'], report['destination_folder']), ('Friday', 'Cloud9Music'))
        self.assertEqual([p['id'] for p in report['playlists']], [report['choices'][0]['id']])

    def test_list_songs_carry_their_details_and_change_no_file(self):
        write_tags(self.songs[0], {'Serato BeatGrid': beatgrid(STEADY)})
        before = [song.read_bytes() for song in self.songs]
        source = ListSource('Set', [
            {'path': str(self.songs[0]), 'title': 'T', 'artist': 'A', 'genre': 'G', 'bpm': '124.5', 'key': 'Am',
             'duration': 61.4},
            {'path': str(self.songs[1]), 'title': None, 'artist': None, 'bpm': None, 'duration': 'x'},
            {'path': None, 'title': 'Nowhere'}])
        report = self.sync(self.engine(), source=source)
        self.assertEqual(report['summary']['tag_files'], 0)
        self.assertEqual(self.serato('select name,artist,genre,bpm,key,length_sec from asset order by id'), [
            ('T', 'A', 'G', 124.5, 'Am', 61), ('two', '', '', None, '', None)])
        self.assertEqual([w['message'] for w in report['warnings']], [
            "Cloud9Music can't find this song on this Mac. Put the file back, then check again: Nowhere"])
        self.assertEqual([song.read_bytes() for song in self.songs], before)

    def test_ownership_is_kept_apart_from_rekordbox_crates(self):
        engine = self.engine()
        self.sync(engine)
        self.sync(engine, source=self.list_source('Friday', self.songs[0]))
        self.assertEqual(self.crate_names(), [TODAY, 'All Tracks', 'Set', 'Cloud9Music', 'Friday'])
        self.assertEqual([row['name'] for row in engine.catalog(self.settings, 'serato')], ['Cloud9Music', 'Friday'])
        self.serato("update container set name='Edited' where name='Friday'")
        self.assertEqual(engine.preview(self.settings, None)['summary']['crates_added'], 0)

    def test_undo_of_a_send_puts_the_ownership_back(self):
        engine = self.engine()
        first = self.sync(engine, source=self.list_source('Friday', self.songs[0]))
        owned = json.loads((self.state / 'ownership.json').read_text())
        library = self.root.read_bytes()
        second = self.sync(engine, source=self.list_source('Saturday', self.songs[1]))
        engine.restore(second['id'])
        self.assertEqual(json.loads((self.state / 'ownership.json').read_text()), owned)
        self.assertEqual(self.root.read_bytes(), library)
        engine.restore(first['id'])
        self.assertEqual(json.loads((self.state / 'ownership.json').read_text()), {})
        self.assertEqual(self.root.read_bytes(), self.before)

    def test_an_edited_set_gets_a_new_crate_beside_the_others(self):
        changes = {'renamed': ("update container set name='Mine' where name='Friday'", 'Friday'),
                   'deleted': ("delete from container_asset where container_id=(select id from container "
                               "where name='Friday'); delete from container where name='Friday'", 'Friday'),
                   'emptied': ("delete from container_asset where container_id=(select id from container "
                               "where name='Friday')", 'Friday (2)'),
                   'moved': ("update container set parent_id=1 where name='Friday'", 'Friday')}
        for change, (sql, name) in changes.items():
            with self.subTest(change=change):
                self.tearDown()
                self.setUp()
                engine = self.engine()
                for number, title in enumerate(('Friday', 'Saturday')):
                    self.sync(engine, source=self.list_source(title, self.songs[number]))
                self.sql(self.root, sql)
                kept = self.serato('select * from container where type=1 order by id')
                members = self.serato('select * from container_asset order by id')
                report = self.sync(engine, source=self.list_source('Friday', self.songs[2]))
                self.assertEqual((report['destination_folder'], report['summary']['crates_added']), ('Cloud9Music', 1))
                self.assertEqual(self.serato('select * from container where type=1 order by id')[:-1], kept)
                self.assertEqual(self.serato('select * from container_asset order by id')[:-1], members)
                self.assertEqual(self.serato('select c.name, p.name from container c join container p '
                                             'on p.id=c.parent_id order by c.id desc limit 1'),
                                 [(name, 'Cloud9Music')])
                again = engine.preview(self.settings, None, source=self.list_source('Friday', self.songs[2]))
                self.assertEqual((again['summary']['crates_added'], again['summary']['crates_updated'],
                                  again['summary']['memberships_changed']), (0, 0, 0))

    def test_an_edited_set_never_disturbs_the_next_send(self):
        engine = self.engine()
        self.sync(engine, source=self.list_source('Set 0', self.songs[0]))
        for number in range(1, 4):
            self.serato('update container set name=? where name=?', f'Mine {number}', f'Set {number - 1}')
            self.sync(engine, source=self.list_source(f'Set {number}', self.songs[0]))
        self.assertEqual(self.crate_names(), ['Cloud9Music', 'Mine 1', 'Mine 2', 'Mine 3', 'Set 3'])

    def test_a_song_added_to_the_cloud9music_crate_itself_keeps_it_in_use(self):
        engine = self.engine()
        self.sync(engine, source=self.list_source('Friday', self.songs[0]))
        self.serato("insert into container_asset(revision,container_id,space_asset_id,list_order) "
                    "select 1,id,(select min(id) from space_asset),1 from container where name='Cloud9Music'")
        self.sync(engine, source=self.list_source('Friday', self.songs[1]))
        self.assertEqual(self.crate_names(), ['Cloud9Music', 'Friday'])
        self.assertEqual((self.crate('Cloud9Music'), self.crate('Friday')),
                         ([str(self.songs[0])], [str(self.songs[1])]))

    def test_a_changed_cloud9music_crate_or_library_gets_a_new_one(self):
        changes = {'renamed': "update container set name='Mine' where name='Cloud9Music'",
                   'deleted': "pragma foreign_keys=on; delete from container where name='Cloud9Music'",
                   'another library': 'update serato set time_created=12345'}
        for change, sql in changes.items():
            with self.subTest(change=change):
                self.tearDown()
                self.setUp()
                engine = self.engine()
                self.sync(engine, source=self.list_source('Friday', self.songs[0]))
                self.sql(self.root, sql)
                kept = self.serato('select * from container where type=1')
                name = 'Cloud9Music (2)' if change == 'another library' else 'Cloud9Music'
                for title in ('Friday', 'Saturday'):
                    report = self.sync(engine, source=self.list_source(title, self.songs[1]))
                    self.assertEqual(report['destination_folder'], name)
                self.assertLessEqual(set(kept), set(self.serato('select * from container')))
                self.assertEqual(self.crate_names()[-3:], [name, 'Friday', 'Saturday'])

    def test_new_sets_go_after_the_ones_already_there(self):
        engine = self.engine()
        for title in ('Friday', 'Saturday', 'Sunday'):
            self.sync(engine, source=self.list_source(title, self.songs[0]))
        order = "select name from container where name in ('Friday','Saturday','Sunday') order by list_order desc"
        self.assertEqual(self.serato(order), [('Sunday',), ('Saturday',), ('Friday',)])
        self.assertEqual(self.serato('select count(distinct list_order) from container c where c.parent_id='
                                     "(select id from container where name='Cloud9Music')"), [(3,)])
        self.serato("update container set list_order=9 where name='Friday'")
        self.sync(engine, source=self.list_source('Friday', self.songs[1]))
        self.assertEqual(self.serato("select list_order from container where name='Friday'"), [(9,)])

    def test_the_djs_own_cloud9music_crate_is_left_alone(self):
        self.serato("insert into container(id,revision,parent_id,name,type,list_order,space_id)"
                    " values(5,1,1,'cloud9music',1,1,8)")
        report = self.sync(self.engine(), source=self.list_source('Friday', self.songs[0]))
        self.assertEqual(report['destination_folder'], 'Cloud9Music (2)')

    def write_xml(self):
        library = Library({str(i): Track(str(i), str(song), title=f'Title {i}', cues=[Cue(500 + i, slot=0)])
                           for i, song in enumerate(self.songs)},
                          [Playlist('f', 'Folder', folder=True), Playlist('a', 'Night', 'f', tracks=['1', '0', '1']),
                           Playlist('g', 'Later', tracks=['2'])])
        path = self.tmp / 'export.xml'
        path.write_bytes(make_library_export(library, '2026-12-18', lambda: None)[0])
        return path

    def test_a_rekordbox_xml_file_sends_the_chosen_playlists_with_cues(self):
        engine, source = self.engine(), FileSource(self.write_xml())
        choices = engine.catalog(self.settings, source)
        self.assertEqual([row['name'] for row in choices],
                         ['Cloud9Music · 2026-12-18', 'Folder', 'Night', 'Later', 'All Tracks'])
        night = next(row['id'] for row in choices if row['name'] == 'Night')
        report = self.sync(engine, [night], source=source)
        self.assertEqual(self.crate('Night'), [str(self.songs[i]) for i in (1, 0, 1)])
        self.assertEqual((report['summary']['cue_files'], report['summary']['available_tracks']), (2, 2))
        self.assertEqual(read_tags(self.songs[2]), {})
        self.assertEqual(self.serato('select count(*) from asset'), [(2,)])
        self.assertEqual(report['summary']['source_tracks'], 2)

    def test_folders_in_an_xml_file_keep_their_nesting(self):
        self.sync(self.engine(), source=FileSource(self.write_xml()))
        parents = dict(self.serato('select c.name, p.name from container c join container p on p.id=c.parent_id '
                                   'where c.type=1'))
        self.assertEqual(parents, {'Cloud9Music': 'Serato Library root', 'Cloud9Music · 2026-12-18': 'Cloud9Music',
                                   'Folder': 'Cloud9Music · 2026-12-18', 'Night': 'Folder',
                                   'Later': 'Cloud9Music · 2026-12-18', 'All Tracks': 'Cloud9Music · 2026-12-18'})

    def test_a_set_inside_an_edited_folder_stays_where_the_dj_has_it(self):
        engine, source = self.engine(), FileSource(self.write_xml())
        self.sync(engine, source=source)
        self.serato("update container set name='Mine' where name='Folder'")
        kept = self.serato("select * from container where name in ('Mine','Night') order by id")
        self.sync(engine, source=source)
        after = self.serato('select * from container order by id')
        self.assertLessEqual(set(kept), set(after))
        self.assertEqual(self.crate_names().count('Night'), 2)
        self.assertEqual(self.crate_names().count('Later'), 1)

    def test_a_playlist_file_changing_while_it_is_read_is_refused(self):
        path, real = self.write_m3u(self.songs[0]), sources.read_any

        def read(name):
            library = real(name)
            path.write_text(f'{self.songs[1]}\n')
            return library

        self.patch('libsync.sources.read_any', read)
        with self.assertRaisesRegex(SyncError, 'list.m3u8 changed while it was being read'):
            self.engine().preview(self.settings, None, source=FileSource(path))

    def test_broken_characters_and_empty_names_are_made_usable(self):
        engine = self.engine()
        report = self.sync(engine, source=ListSource('Fri\ud83cday', [
            {'path': str(self.songs[0]), 'title': 'T\udc80', 'artist': '\ud800'},
            {'path': '/nowhere/\udcff.mp3', 'title': 'x'}]))
        self.assertEqual(report['source'], 'Fri\ufffdday')
        self.assertEqual(self.crate('Fri\ufffdday'), [str(self.songs[0])])
        self.assertEqual(self.serato('select name,artist from asset'), [('T\ufffd', '\ufffd')])
        for name in ('', '  '):
            self.assertEqual(self.sync(engine, source=ListSource(name, [{'path': str(self.songs[1])}]))['source'],
                             'Untitled')
        self.assertEqual(self.crate_names(), ['Cloud9Music', 'Fri\ufffdday', 'Untitled'])

    def test_a_playlist_file_changed_after_the_review_stops_the_sync(self):
        path = self.write_xml()
        engine = self.engine()
        report = engine.preview(self.settings, None, source=FileSource(path))
        path.write_bytes(path.read_bytes() + b'\n')
        with self.assertRaisesRegex(SyncError, 'export.xml changed'):
            engine.apply(report['id'], tags=True)
        self.assertEqual(self.root.read_bytes(), self.before)

    def write_m3u(self, *songs, name='list.m3u8'):
        path = self.tmp / name
        path.write_text('#EXTM3U\n' + ''.join(f'#EXTINF:60,Artist - Label\n{song}\n' for song in songs))
        return path

    def test_an_m3u_label_never_replaces_details_serato_has(self):
        self.serato("insert into asset(id,revision,portable_id,file_name,type,name,artist)"
                    " values(1,1,?,'one.wav','audio','Real title','Real artist')", str(self.songs[0])[1:])
        self.sync(self.engine(), source=FileSource(self.write_m3u(*self.songs[:2])))
        self.assertEqual(self.serato('select name,artist from asset order by id'),
                         [('Real title', 'Real artist'), ('Artist - Label', '')])

    def test_two_m3u_files_are_two_playlists(self):
        engine = self.engine()
        self.sync(engine, source=FileSource(self.write_m3u(self.songs[0], name='one.m3u8')))
        self.sync(engine, source=FileSource(self.write_m3u(self.songs[1], name='two.m3u8')))
        self.assertEqual((self.crate('one'), self.crate('two')), ([str(self.songs[0])], [str(self.songs[1])]))

    def test_two_files_with_the_same_name_are_numbered(self):
        engine, files = self.engine(), []
        for number, song in enumerate(self.songs):
            folder = self.tmp / f'folder {number}'
            folder.mkdir()
            files.append(folder / 'Friday.m3u8')
            files[-1].write_text(f'{song}\n')
            self.sync(engine, source=FileSource(files[-1]))
        self.sync(engine, source=FileSource(files[1]))
        self.assertEqual(self.crate_names(), ['Cloud9Music', 'Friday', 'Friday (2)', 'Friday (3)'])
        self.assertEqual(self.crate('Friday (2)'), [str(self.songs[1])])

    def test_cloud_only_songs_in_a_file_are_listed_and_never_opened(self):
        for path in (self.write_xml(), self.write_m3u(*self.songs)):
            with self.subTest(path=path.name):
                self.put_in_cloud(*self.songs[:2])
                report = self.sync(self.engine(), source=FileSource(path))
                listed = [w for w in report['warnings'] if w['code'] == 'cloud_placeholder']
                self.assertEqual(len(listed), 2)
                self.assertTrue(all(w['message'].startswith('In the cloud, not on this Mac') for w in listed))
                self.assertEqual(report['summary']['available_tracks'], 1)

    def test_missing_songs_in_a_file_are_listed_once(self):
        report = self.engine().preview(self.settings, None,
                                       source=FileSource(self.write_m3u(self.songs[0], '/nowhere/x.mp3')))
        self.assertEqual(report['warning_counts'], {'missing_file': 1})

    def test_a_decomposed_accent_reuses_the_serato_entry(self):
        song = make_wav(self.tmp / 'music' / 'Caf\u00e9 <&> \U0001f3b6.wav')
        self.serato("insert into asset(id,revision,portable_id,file_name,type,name) values(1,1,?,'x','audio','Old')",
                    str(song)[1:].replace('\u00e9', 'e\u0301'))
        name = '"Set" <&> e\u0301 \U0001f3b6'
        self.sync(self.engine(), source=ListSource(name, [{'path': str(song), 'title': 'New'}]))
        self.assertEqual(self.serato('select id,name from asset'), [(1, 'New')])
        self.assertEqual(self.crate_names(), ['Cloud9Music', name])


class FromSerato(SyncCase):
    def setUp(self):
        super().setUp()
        for ident, parent, name in ((2, 1, 'DJ Sets'), (3, 2, 'Tonight'), (4, 2, 'Rekordbox Sync · 2026-11-22'),
                                    (5, 4, 'Ignore'), (6, 2, 'Renamed Archive'), (7, 6, 'Archived Child'),
                                    (8, 2, 'Moved Synced Crate')):
            self.serato('insert into container(id,revision,parent_id,name,type,list_order,space_id)'
                        ' values(?,1,?,?,1,?,8)', ident, parent, name, ident)
        for ident, song in enumerate(self.songs[:2], 1):
            self.serato("insert into asset(id,revision,portable_id,file_name,type,name) values(?,1,?,?,'audio',?)",
                        ident, str(song)[1:], song.name, song.stem)
            self.serato('insert into space_asset(id,asset_id,space_id) values(?,?,8)', ident, ident)
            self.serato('insert into container_asset(revision,container_id,space_asset_id,list_order)'
                        ' values(1,3,?,?)', ident, 3 - ident)

    def own(self, **state):
        with closing(sqlite3.connect(self.root)) as db:
            state['identity'] = ownership_identity(db, state)
        return state

    def save_ownership(self, state):
        self.state.mkdir(exist_ok=True)
        atomic_json(self.state / 'ownership.json', {'forward:' + json.dumps(['any', str(self.root)]): state})

    def test_the_xml_keeps_order_and_leaves_out_crates_made_from_rekordbox(self):
        self.save_ownership(self.own(archived_root_ids=[6], playlists={'source-id': 8}))
        before = fingerprint(self.root)
        engine = self.engine()
        report = engine.preview_xml(self.settings, None)
        self.assertEqual([crate['id'] for crate in report['choices']], ['2', '3'])
        self.assertEqual([crate['id'] for crate in engine.catalog(self.settings, 'serato')], ['2', '3'])
        self.assertFalse((self.state / 'jobs' / report['id'] / 'rekordbox.xml').exists())
        with self.assertRaisesRegex(SyncError, 'current library'):
            engine.preview_xml(self.settings, ['4'])
        text = engine.export_xml(report['id'])
        xml = ET.fromstring(text)
        self.assertEqual(xml.find('PRODUCT').attrib['Version'], '1.2.3')
        self.assertEqual(engine.history()[0]['export_name'], f'Serato Sync · {date.today().isoformat()}.xml')
        node, = xml.findall(".//NODE[@Name='Tonight']")
        locations = {t.get('TrackID'): t.get('Location') for t in xml.findall('./COLLECTION/TRACK')}
        self.assertEqual([locations[t.get('Key')] for t in node],
                         [s.as_uri().replace('file:///', 'file://localhost/') for s in reversed(self.songs[:2])])
        self.assertEqual(fingerprint(self.root), before)
        with self.assertRaisesRegex(SyncError, 'Export it instead'):
            engine.apply(report['id'], tags=True)
        with self.assertRaisesRegex(SyncError, 'nothing to undo'):
            engine.restore(report['id'])
        self.serato("update container set name='Changed' where id=3")
        self.assertEqual(engine.export_xml(report['id']), text)

    def test_a_crate_with_songs_and_crates_counts_as_a_playlist(self):
        engine = self.engine()
        count = lambda: engine.preview_xml(self.settings, ['2'])['summary']['playlists']
        bare = count()
        self.serato('insert into container_asset(revision,container_id,space_asset_id,list_order) values(1,2,1,1)')
        self.assertEqual(count(), bare + 1)

    def test_only_the_chosen_branch_is_exported(self):
        engine = self.engine()
        xml = ET.fromstring(engine.export_xml(engine.preview_xml(self.settings, ['3'])['id']))
        self.assertEqual([node.get('Name') for node in xml.findall('./PLAYLISTS/NODE/NODE/NODE/NODE')], ['Tonight'])

    def test_an_xml_review_expires_after_an_hour(self):
        engine = self.engine()
        report = engine.preview_xml(self.settings, None)
        self.patch('libsync.engine.time.time', return_value=report['created'] + 3601)
        with self.assertRaisesRegex(SyncError, 'more than an hour old'):
            engine.export_xml(report['id'])
        self.assertFalse((self.state / 'jobs' / report['id'] / 'rekordbox.xml').exists())

    def test_an_xml_review_of_a_library_that_changed_meanwhile_is_not_exported(self):
        real = module.make_export

        def export(*args, **kwargs):
            result = real(*args, **kwargs)
            info = self.root.stat()
            os.utime(self.root, ns=(info.st_atime_ns, info.st_mtime_ns + 10**9))
            return result

        engine = self.engine()
        with unittest.mock.patch.object(module, 'make_export', export):
            report = engine.preview_xml(self.settings, None)
        self.assertTrue(report['stale'])
        with self.assertRaisesRegex(SyncError, 'Serato DJ changed during the check'):
            engine.export_xml(report['id'])

    def test_a_damaged_serato_library_is_explained_everywhere(self):
        self.root.write_bytes(b'not a database')
        engine = self.engine()
        for action in (lambda: engine.catalog(self.settings, 'serato'),
                       lambda: engine.preview(self.settings, None),
                       lambda: engine.preview_xml(self.settings, None),
                       lambda: engine.export_m3u(self.settings, None, self.tmp / 'out', source='serato')):
            with self.assertRaisesRegex(SyncError, "couldn't read your Serato library .*Open Serato DJ, quit it"):
                action()

    def test_a_rekordbox_problem_is_never_blamed_on_serato(self):
        self.patch('libsync.engine.playlist_catalog', side_effect=sqlite3.DatabaseError('broken'))
        self.patch('libsync.engine.read_library', side_effect=sqlite3.DatabaseError('broken'))
        engine = self.engine()
        for action in (lambda: engine.catalog(self.settings, 'rekordbox'),
                       lambda: engine.export_m3u(self.settings, None, self.tmp / 'out', source='rekordbox')):
            with self.assertRaisesRegex(sqlite3.DatabaseError, '^broken$'):
                action()

    def test_a_library_changed_before_the_export_is_refused(self):
        engine = self.engine()
        report = engine.preview_xml(self.settings, None)
        self.serato("update container set name='Changed' where id=3")
        with self.assertRaisesRegex(SyncError, 'changed since the review'):
            engine.export_xml(report['id'])
        self.assertEqual(engine.history(), [])

    def test_a_song_changed_before_the_export_is_refused(self):
        engine = self.engine()
        report = engine.preview_xml(self.settings, None)
        self.songs[0].unlink()
        with self.assertRaisesRegex(SyncError, 'changed since the review'):
            engine.export_xml(report['id'])

    def test_crates_stay_visible_when_ownership_cannot_be_verified(self):
        self.save_ownership({'playlists': {'old': 8}})
        names = [crate['name'] for crate in self.engine().catalog(self.settings, 'serato')]
        self.assertIn('Moved Synced Crate', names)

    def test_what_the_xml_cannot_hold_names_the_songs(self):
        self.serato("update asset set color=1193046, artist='Artist' where id=1")
        engine = self.engine()
        report = engine.preview_xml(self.settings, None)
        color, = [entry for entry in report['not_transferred'] if entry['field'] == 'color']
        self.assertEqual(color['tracks'], ['Artist - one'])
        self.assertEqual(report['summary']['not_transferred'], len(report['not_transferred']))
        engine.export_xml(report['id'])
        self.assertEqual(engine.status['not_transferred'], report['not_transferred'])

    def test_an_empty_library_loses_nothing(self):
        self.serato('delete from container_asset')
        report = self.engine().preview_xml(self.settings, None)
        self.assertEqual((report['not_transferred'], report['warnings']), ([], []))

    def test_cloud_only_songs_are_listed_and_never_opened(self):
        self.put_in_cloud(self.songs[0])
        report = self.engine().preview_xml(self.settings, None)
        self.assertEqual(report['warning_counts'], {'cloud_placeholder': 1})
        self.assertTrue(report['warnings'][0]['message'].startswith('In the cloud, not on this Mac'))

    def test_a_playlist_file_becomes_a_rekordbox_xml(self):
        path = self.tmp / 'list.m3u'
        path.write_text(f'{self.songs[2]}\n/nowhere/x.mp3\n')
        engine = self.engine()
        report = engine.preview_xml(self.settings, None, source=FileSource(path))
        self.assertEqual((report['source'], report['summary']['available_tracks'],
                          report['summary']['source_tracks']), ('list.m3u', 1, 2))
        self.assertEqual(report['warning_counts'], {'collection_skipped': 1})
        exported = self.tmp / 'out.xml'
        exported.write_text(engine.export_xml(report['id']), encoding='utf-8')
        library = read_playlist_file(exported)
        self.assertEqual([track.path for track in library.tracks.values()], [str(self.songs[2])])
        self.assertIn('Version="1.2.3"', exported.read_text())

    def test_playlists_export_as_m3u8_from_every_source(self):
        path = self.tmp / 'list.m3u'
        path.write_text(f'{self.songs[2]}\n')
        engine = self.engine()
        for source, selected, relative, songs in (
                ('rekordbox', ['p'], 'Set.m3u8', self.songs[:2]),
                ('serato', ['3'], 'DJ Sets/Tonight.m3u8', self.songs[1::-1]),
                (FileSource(path), None, 'list.m3u8', self.songs[2:])):
            with self.subTest(source=source):
                folder = self.tmp / f'out {len(songs)} {selected}'
                result = engine.export_m3u(self.settings, selected, folder, source=source)
                self.assertEqual((result['folder'], result['songs'], result['skipped']), (str(folder), len(songs), 0))
                lines = (folder / relative).read_text().splitlines()
                self.assertEqual([line for line in lines if not line.startswith('#')], [str(s) for s in songs])
        with self.assertRaisesRegex(SyncError, 'Choose rekordbox'):
            engine.export_m3u(self.settings, None, self.tmp / 'x', source='traktor')
        self.assertEqual({p.name for p in self.state.iterdir()}, {'jobs', 'operation.lock'})

    def test_m3u_files_leave_out_crates_made_from_rekordbox(self):
        self.save_ownership(self.own(archived_root_ids=[6], playlists={'source-id': 8}))
        out = self.tmp / 'out'
        self.engine().export_m3u(self.settings, None, out, source='serato')
        self.assertEqual([str(path.relative_to(out)) for path in out.rglob('*.m3u8')], ['DJ Sets/Tonight.m3u8'])


class Catalogs(SyncCase):
    def test_the_rekordbox_tree_is_read_again_only_after_a_change(self):
        engine = self.engine()
        reads = self.patch('libsync.engine.playlist_catalog', side_effect=module.playlist_catalog)
        tree = [{'id': 'p', 'parent': 'root', 'name': 'Set', 'folder': False, 'songs': 2}]
        self.assertEqual([engine.catalog(self.settings, 'rekordbox') for _ in range(2)], [tree, tree])
        self.assertEqual(reads.call_count, 1)
        self.add_playlist('q', 'New')
        self.assertEqual(len(engine.catalog(self.settings, 'rekordbox')), 2)

    def test_the_serato_tree_follows_what_cloud9music_owns(self):
        self.serato('insert into container(id,revision,parent_id,name,type,list_order,space_id)'
                    " values(2,1,1,'Mine',1,1,8)")
        engine = self.engine()
        self.assertEqual([row['name'] for row in engine.catalog(self.settings, 'serato')], ['Mine'])
        with closing(sqlite3.connect(self.root)) as db:
            state = {'playlists': {'p': 2}, 'identity': ownership_identity(db, {'playlists': {'p': 2}})}
        atomic_json(self.state / 'ownership.json', {'forward:' + json.dumps(['any', str(self.root)]): state})
        self.assertEqual(engine.catalog(self.settings, 'serato'), [])

    def counts(self, source):
        return {row['name']: row['songs'] for row in self.engine().catalog(self.settings, source)}

    def test_every_source_counts_its_songs(self):
        self.add_playlist('f', 'Folder', folder=True)
        self.add_playlist('g', 'Inner', parent='f', folder=True)
        self.add_playlist('q', 'Twice', ['3', '3', '1'], parent='g')
        self.add_playlist('r', 'Beside', ['1'], parent='f')
        self.add_playlist('e', 'Empty')
        self.assertEqual(self.counts('rekordbox'),
                         {'Set': 2, 'Folder': 4, 'Inner': 3, 'Twice': 3, 'Beside': 1, 'Empty': 0})

        for ident, parent, name in ((2, 1, 'Mine'), (3, 2, 'Below'), (4, 1, 'Bare')):
            self.serato('insert into container(id,revision,parent_id,name,type,list_order,space_id)'
                        ' values(?,1,?,?,1,1,8)', ident, parent, name)
        for ident, kind, crates in ((1, 'audio', (2, 3)), (2, 'audio', (3,)), (3, 'video', (3,))):
            self.serato('insert into asset(id,revision,portable_id,file_name,type) values(?,1,?,?,?)',
                        ident, f'{ident}.wav', f'{ident}.wav', kind)
            self.serato('insert into space_asset(id,asset_id,space_id) values(?,?,8)', ident, ident)
            for crate in crates:
                self.serato('insert into container_asset(revision,container_id,space_asset_id,list_order)'
                            ' values(1,?,?,1)', crate, ident)
        self.assertEqual(self.counts('serato'), {'Mine': 3, 'Below': 2, 'Bare': 0})

        m3u, xml = self.tmp / 'a.m3u8', self.tmp / 'b.xml'
        m3u.write_text(f'{self.songs[0]}\n{self.tmp / "gone.wav"}\n')
        self.assertEqual(self.counts(FileSource(m3u)), {'a': 2})
        xml.write_text('''<DJ_PLAYLISTS><COLLECTION><TRACK TrackID="1" Name="One" Location="/x/one.wav"/></COLLECTION>
            <PLAYLISTS><NODE Type="0" Name="ROOT"><NODE Type="0" Name="Folder"><NODE Type="1" Name="Set">
            <TRACK Key="1"/><TRACK Key="1"/></NODE></NODE></NODE></PLAYLISTS></DJ_PLAYLISTS>''')
        self.assertEqual(self.counts(FileSource(xml)), {'Folder': 2, 'Set': 2})

    def test_a_tree_is_never_reused_for_another_file(self):
        engine, first, second = self.engine(), self.tmp / 'a.m3u8', self.tmp / 'b.m3u8'
        first.write_text(f'{self.songs[0]}\n')
        os.link(first, second)
        self.assertEqual([[row['name'] for row in engine.catalog(self.settings, FileSource(path))]
                          for path in (first, second)], [['a'], ['b']])
        other = self.tmp / 'Serato' / 'other' / 'root.sqlite'
        other.parent.mkdir()
        other.write_bytes(self.before)
        self.serato('insert into container(id,revision,parent_id,name,type,list_order,space_id)'
                    " values(2,1,1,'Mine',1,1,8)")
        self.assertEqual([len(engine.catalog(Settings('', str(path)), 'serato')) for path in (self.root, other)],
                         [1, 0])

    def test_history_lists_only_as_many_as_asked(self):
        engine = self.engine()
        sent = [self.sync(engine, source=ListSource(f'Set {number}', [{'path': str(self.songs[0])}]))['id']
                for number in range(3)]
        for number, ident in enumerate(sent):
            os.utime(self.state / 'jobs' / ident / 'journal.json', (number + 1,) * 2)
        self.assertEqual([entry['id'] for entry in engine.history(limit=2)], sent[:0:-1])
        self.assertEqual(len(engine.history(limit=None)), 3)

    def test_a_library_copy_left_by_a_killed_read_is_removed(self):
        engine = self.engine()
        leftover = self.state / 'catalog-old'
        leftover.mkdir()
        (leftover / 'master.db').write_bytes(b'copy')
        engine.catalog(self.settings, 'rekordbox')
        self.assertFalse(leftover.exists())

    def test_the_apps_may_be_open_while_choosing(self):
        self.patch('libsync.safety.running_dj_apps', return_value=['rekordbox'])
        engine = Engine(self.state, '1')
        self.assertEqual(len(engine.catalog(self.settings, 'rekordbox')), 1)
        self.assertEqual(engine.preview(self.settings, None)['status'], 'ready')


class XmlReadBack(SyncCase):
    def test_details_survive_the_xml(self):
        library = Library({'t': Track('t', str(self.songs[0]), title='T', color_rgb='FF007F', track_number='4',
                                      disc_number='2', grouping='Warmup')})
        path = self.tmp / 'out.xml'
        path.write_bytes(make_library_export(library, '2026-12-18', lambda: None)[0])
        track, = read_playlist_file(path).tracks.values()
        self.assertEqual((track.color_rgb, track.track_number, track.disc_number, track.grouping),
                         ('FF007F', '4', '2', 'Warmup'))

    def test_cues_loops_and_grid_survive_the_xml(self):
        cues = [Cue(1000, slot=3, label='Hot', color=(1, 2, 3)), Cue(2000, 4000, label='Loop'), Cue(5000, label='Mem')]
        grid = base64.b64encode(beatgrid(variable_beats())).decode()
        library = Library({'t': Track('t', str(self.songs[0]), cues=cues, grid=grid)})
        path = self.tmp / 'out.xml'
        path.write_bytes(make_library_export(library, '2026-12-18', lambda: None)[0])
        track, = read_playlist_file(path).tracks.values()
        self.assertEqual(track.cues, cues)
        segments = grid_segments(beatgrid(track.beats))
        for index, (time, _, _) in enumerate(variable_beats()):
            self.assertAlmostEqual(beat_at(segments, index), time, delta=.003)

    def test_loop_labels_from_both_writers_survive_the_xml(self):
        for label in ('', 'A', '\u00c9cho loop'):
            for padding in (b'', b'\0'):
                with self.subTest(label=label, padding=padding):
                    data = (struct.pack('>BBII', 0, 3, 1250, 2750) + b'\xff' * 4 + b'\0\x27\xaa\xe1\0\0' + padding
                            + label.encode('utf-8') + b'\0')
                    xml = ET.fromstring('<DJ_PLAYLISTS><COLLECTION><TRACK TrackID="1" Location="missing.wav"/>'
                                        '</COLLECTION><PLAYLISTS/></DJ_PLAYLISTS>')
                    append_markers(xml.find('./COLLECTION/TRACK'),
                                   {'Serato Markers2': encode_markers([('LOOP', data)])})
                    path = self.tmp / 'loops.xml'
                    path.write_bytes(ET.tostring(xml))
                    library = read_playlist_file(path)
                    self.assertEqual(library.tracks['1'].cues, [Cue(1250, 2750, label=label, color=(39, 170, 225))])
                    self.assertNotIn('playlist_marker', {w['code'] for w in library.warnings})

    def test_a_tempo_ramp_goes_to_serato_and_back_to_xml(self):
        beats, position = [], .137
        for index in range(64):
            bpm = 98 + index * .75
            beats.append((round(position, 3), index % 4 + 1, bpm))
            position += 60 / bpm
        self.add_grid('1', beats)
        engine = self.engine()
        self.sync(engine)
        self.serato("update container set name='Mine' where name=?", TODAY)
        (self.state / 'ownership.json').unlink()
        xml = ET.fromstring(engine.export_xml(engine.preview_xml(self.settings, None)['id']))
        track, = [t for t in xml.findall('./COLLECTION/TRACK') if t.get('Name') == 'one']
        tempos = track.findall('TEMPO')
        self.assertEqual(len(tempos), len(beats))
        for tempo, (time, meter, _) in zip(tempos, beats):
            self.assertAlmostEqual(float(tempo.get('Inizio')), time, delta=.002)
            self.assertEqual(int(tempo.get('Battito')), meter)
        self.assertAlmostEqual(float(tempos[-1].get('Bpm')), beats[-1][2], places=3)


if __name__ == '__main__':
    unittest.main()
