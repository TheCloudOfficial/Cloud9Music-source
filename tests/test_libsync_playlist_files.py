"""libsync.playlist_files and libsync.music_xml: reading M3U, rekordbox XML and Apple Music XML.

Run: .venv/bin/python -m unittest tests.test_libsync_playlist_files
"""
import base64
import io
import os
import plistlib
import shutil
import signal
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import mutagen  # noqa: E402

from libsync import music_xml, playlist_files  # noqa: E402
from libsync.model import Cue  # noqa: E402
from libsync.music_xml import read_music_xml  # noqa: E402
from libsync.playlist_files import _colour_rgb, read_any, read_playlist_file  # noqa: E402
from libsync.rekordbox_library import read_library  # noqa: E402
from libsync.safety import SyncError  # noqa: E402
from libsync.tags import beatgrid  # noqa: E402
from tests.libsync_helpers import make_wav  # noqa: E402

UNREADABLE = ("That isn't a playlist file Cloud9Music can read. "
              'Choose an M3U, a rekordbox XML or an Apple Music XML.')
XML = '''<?xml version="1.0" encoding="UTF-8"?>
<DJ_PLAYLISTS><COLLECTION>
<TRACK TrackID="1" Name="First" Artist="Artist" AverageBpm="123.4" Tonality="Am" Location="first.wav"/>
<TRACK TrackID="2" Name="Missing" Location="missing.wav"/>
</COLLECTION><PLAYLISTS><NODE Type="0" Name="ROOT">
<NODE Type="0" Name="Folder">
<NODE Type="1" Name="Set" KeyType="0"><TRACK Key="2"/><TRACK Key="1"/><TRACK Key="99"/></NODE>
<NODE Type="1" Name="Set" KeyType="0"><TRACK Key="1"/></NODE></NODE>
<NODE Type="1" Name="Set" KeyType="0"><TRACK Key="1"/></NODE>
</NODE></PLAYLISTS></DJ_PLAYLISTS>'''


def export(path, first, second, *, reverse=False):
    document = {'Major Version': 1, 'Library Persistent ID': 'LIBRARY123', 'Tracks': {
        '1': {'Track ID': 1, 'Persistent ID': 'TRACK1', 'Name': 'Same tags', 'Artist': 'Artist',
              'Location': first.as_uri(), 'Total Time': 4000, 'BPM': 124, 'Rating': 80, 'Play Count': 3},
        '2': {'Track ID': 2, 'Persistent ID': 'TRACK2', 'Name': 'Same tags', 'Artist': 'Artist',
              'Location': second.as_uri(), 'Total Time': 4000},
        '3': {'Track ID': 3, 'Persistent ID': 'TRACK3', 'Name': 'Missing',
              'Location': (path.parent / 'missing.wav').as_uri()},
    }, 'Playlists': [
        {'Name': 'Folder', 'Playlist ID': 10, 'Playlist Persistent ID': 'FOLDER', 'Folder': True},
        {'Name': 'Set', 'Playlist ID': 11, 'Playlist Persistent ID': 'SET', 'Parent Persistent ID': 'FOLDER',
         'Playlist Items': [{'Track ID': 2}, {'Track ID': 1}]
         if reverse else [{'Track ID': 1}, {'Track ID': 2}, {'Track ID': 3}]},
        {'Name': 'Smart', 'Playlist ID': 12, 'Playlist Persistent ID': 'SMART', 'Smart Info': b'opaque',
         'Playlist Items': [{'Track ID': 2}, {'Track ID': 99}]},
    ]}
    path.write_bytes(plistlib.dumps(document))
    return document


class Temp(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()

    def write(self, name, text):
        path = self.tmp / name
        path.write_text(text, encoding='utf-8')
        return path

    def assert_warns(self, library, code):
        self.assertIn(code, [warning['code'] for warning in library.warnings])

    def count_warnings(self, library, code):
        return sum(warning['code'] == code for warning in library.warnings)


class M3U(Temp):
    def test_relative_order_metadata_missing_files_and_stable_ids(self):
        present = make_wav(self.tmp / 'A B.wav')
        path = self.write('Set.m3u8', '\ufeff#EXTM3U\n#EXTINF:12,Opening\nA B.wav\nmissing.wav\n')
        before = path.read_bytes()
        library = read_playlist_file(path)
        playlist, = library.playlists
        first, missing = [library.tracks[key] for key in playlist.tracks]
        self.assertEqual(playlist.name, 'Set')
        self.assertEqual((first.path, first.title, first.duration), (str(present), 'Opening', 12))
        self.assertEqual(missing.path, str(self.tmp / 'missing.wav'))
        self.assertTrue(any('missing' in warning['message'].lower() for warning in library.warnings))
        self.assertEqual(read_playlist_file(path), library)
        self.assertEqual(path.read_bytes(), before)

    def test_local_uris_windows_paths_and_remote_entries(self):
        local = self.tmp / 'A #.wav'
        path = self.write('Set.m3u', '#EXTM3U\n' + local.as_uri().replace('file:///', 'file://localhost/') +
                          '\nC:\\Music\\One.wav\nhttp://example.invalid/song.mp3\n'
                          'file://remote-server/share/song.mp3\n\\\\server\\share\\song.mp3\n')
        library = read_playlist_file(path)
        self.assertEqual([track.path for track in library.tracks.values()], [str(local), 'C:\\Music\\One.wav'])
        self.assertEqual(len(library.playlists[0].tracks), 2)
        self.assertEqual(self.count_warnings(library, 'playlist_remote'), 3)

    def test_a_decoded_nul_in_a_file_uri_is_skipped(self):
        library = read_playlist_file(self.write('nul.m3u8', 'file://localhost/C:/Music/bad%00.wav\n'))
        self.assertEqual((library.tracks, library.playlists[0].tracks), ({}, []))
        self.assertTrue(library.warnings)

    def test_legacy_encoding_and_strict_m3u8(self):
        path = self.tmp / 'legacy.m3u'
        path.write_bytes('Beyoncé.wav'.encode('cp1252'))
        library = read_playlist_file(path)
        self.assertEqual(next(iter(library.tracks.values())).title, 'Beyoncé')
        self.assert_warns(library, 'playlist_encoding')
        invalid = self.tmp / 'invalid.m3u8'
        invalid.write_bytes(path.read_bytes())
        with self.assertRaisesRegex(SyncError, 'UTF-8'):
            read_playlist_file(invalid)

    def test_an_empty_playlist_is_kept(self):
        library = read_playlist_file(self.write('Empty.m3u8', '#EXTM3U\n'))
        self.assertEqual([playlist.tracks for playlist in library.playlists], [[]])

    def test_a_bad_extension_or_missing_file_is_a_sync_error(self):
        with self.assertRaises(SyncError):
            read_playlist_file(self.tmp / 'missing.m3u')
        with self.assertRaises(SyncError):
            read_playlist_file(self.write('set.txt', 'song.wav'))


class RekordboxXML(Temp):
    def test_hierarchy_order_metadata_and_unresolved_references(self):
        path = self.write('library.xml', XML)
        library = read_playlist_file(path)
        folder, first, second, outside = library.playlists
        self.assertEqual((folder.folder, folder.name, folder.parent), (True, 'Folder', 'root'))
        self.assertEqual((first.parent, second.parent, outside.parent), (folder.id, folder.id, 'root'))
        self.assertEqual((first.order, second.order), (0, 1))
        self.assertEqual(len(set(first.tracks)), 3)
        self.assertEqual([library.tracks[key].title for key in first.tracks],
                         ['Missing', 'First', 'Missing track 99'])
        self.assertEqual((library.tracks['1'].bpm, library.tracks['1'].key), (123.4, 'Am'))
        self.assertEqual(library.tracks['99'].path, '')
        self.assertEqual(read_playlist_file(path), library)

    def test_invalid_or_entity_documents_are_refused(self):
        entity = '<!DOCTYPE DJ_PLAYLISTS [<!ENTITY x "expanded">]><DJ_PLAYLISTS>&x;</DJ_PLAYLISTS>'
        for index, payload in enumerate((b'not xml', b'<OTHER/>', entity.encode(), entity.encode('utf-16'))):
            with self.subTest(index=index):
                path = self.tmp / 'bad.xml'
                path.write_bytes(payload)
                with self.assertRaises(SyncError):
                    read_playlist_file(path)

    def test_location_keys_resolve_url_members(self):
        location = (self.tmp / 'song.wav').as_uri()
        path = self.write('library.xml', f'<DJ_PLAYLISTS><COLLECTION><TRACK TrackID="7" Location="{location}"/>'
                          '</COLLECTION><PLAYLISTS><NODE Type="0" Name="ROOT">'
                          f'<NODE Type="1" Name="Set" KeyType="1"><TRACK Key="{location}"/></NODE>'
                          '</NODE></PLAYLISTS></DJ_PLAYLISTS>')
        self.assertEqual(read_playlist_file(path).playlists[0].tracks, ['7'])

    def test_xml_has_its_own_size_limits(self):
        path = self.write('library.xml', XML)
        with mock.patch.object(playlist_files, '_MAX_BYTES', 4), \
                mock.patch.object(playlist_files, '_MAX_ENTRIES', 1):
            self.assertEqual(read_playlist_file(path), read_any(path))
        for name, message in (('_MAX_XML_BYTES', 'MiB'), ('_MAX_XML_ELEMENTS', 'element or nesting limit')):
            for reader in (read_playlist_file, read_any):
                with self.subTest(limit=name, reader=reader.__name__):
                    with mock.patch.object(playlist_files, name, 4), mock.patch.object(music_xml, 'MAX_BYTES', 4):
                        with self.assertRaisesRegex(SyncError, message):
                            reader(path)

    def test_size_and_nesting_limits_are_explicit(self):
        with mock.patch.object(playlist_files, '_MAX_BYTES', 4):
            with self.assertRaisesRegex(SyncError, '32 MiB'):
                read_playlist_file(self.write('set.m3u', 'long enough'))
        deep = self.write('deep.xml', '<DJ_PLAYLISTS><COLLECTION/><PLAYLISTS>' + '<NODE Type="0">' * 70 +
                          '</NODE>' * 70 + '</PLAYLISTS></DJ_PLAYLISTS>')
        with self.assertRaisesRegex(SyncError, 'nesting limit'):
            read_playlist_file(deep)

    def test_cues_loops_and_a_changing_grid_are_imported(self):
        path = self.write('cues.xml', '''<DJ_PLAYLISTS><COLLECTION><TRACK TrackID="1" Location="missing.wav">
<TEMPO Inizio="0" Bpm="120" Metro="4/4" Battito="1"/>
<TEMPO Inizio="2" Bpm="128" Metro="4/4" Battito="1"/>
<POSITION_MARK Type="0" Start="0.5" Num="2" Name="Hot" Red="1" Green="2" Blue="3"/>
<POSITION_MARK Type="4" Start="1" End="2" Num="-1" Name="Loop" Red="4" Green="5" Blue="6"/>
</TRACK></COLLECTION><PLAYLISTS/></DJ_PLAYLISTS>''')
        track = read_playlist_file(path).tracks['1']
        self.assertEqual(track.cues, [Cue(500, slot=2, label='Hot', color=(1, 2, 3)),
                                      Cue(1000, 2000, label='Loop', color=(4, 5, 6))])
        beats = [(0., 1, 120.), (.5, 2, 120.), (1., 3, 120.), (1.5, 4, 120.), (2., 1, 128.)]
        self.assertEqual(track.beats, beats)
        self.assertEqual(base64.b64decode(track.grid), beatgrid(beats))

    def test_a_pickup_anchor_keeps_its_bar_phase_and_timing(self):
        for beat in (2, 3, 4):
            with self.subTest(beat=beat):
                path = self.write('pickup.xml', '<DJ_PLAYLISTS><COLLECTION><TRACK TrackID="1" Location="missing.wav">'
                                  f'<TEMPO Inizio="0.25" Bpm="120" Metro="4/4" Battito="{beat}"/>'
                                  '</TRACK></COLLECTION><PLAYLISTS/></DJ_PLAYLISTS>')
                library = read_playlist_file(path)
                self.assertNotIn('playlist_grid', [warning['code'] for warning in library.warnings])
                beats = library.tracks['1'].beats
                self.assertEqual(beats[0], (.25, beat, 120))
                self.assertEqual(beats[-1], (.25 + (5 - beat) * .5, 1, 120))

    def test_bad_markers_warn_without_losing_the_track_or_a_valid_marker(self):
        path = self.write('markers.xml', '''<DJ_PLAYLISTS><COLLECTION>
<TRACK TrackID="1" Name="Keep" Location="missing.wav">
<POSITION_MARK Type="0" Start="1" Num="2" Name="Good"/>
<POSITION_MARK Type="0" Start="2" Num="2" Name="Duplicate slot"/>
<POSITION_MARK Type="0" Start="3" Num="99" Name="Unknown slot"/>
<POSITION_MARK Type="0" Start="NaN" Num="3"/>
<POSITION_MARK Type="0" Start="-1" Num="3"/>
<POSITION_MARK Type="4" Start="4" End="3" Num="-1"/>
<POSITION_MARK Type="4" Start="4" Num="-1"/>
<POSITION_MARK Type="9" Start="5" Num="-1"/>
<TEMPO Inizio="0" Bpm="NaN" Metro="4/4" Battito="1"/>
</TRACK></COLLECTION><PLAYLISTS><NODE Type="1" Name="Set"><TRACK Key="1"/></NODE></PLAYLISTS></DJ_PLAYLISTS>''')
        library = read_playlist_file(path)
        track = library.tracks['1']
        self.assertEqual(track.title, 'Keep')
        self.assertEqual([(cue.label, cue.slot) for cue in track.cues],
                         [('Good', 2), ('Duplicate slot', None), ('Unknown slot', None)])
        self.assertEqual((track.beats, track.grid, track.grid_state), ([], '', 'unsupported'))
        self.assertEqual(self.count_warnings(library, 'playlist_marker'), 7)
        self.assert_warns(library, 'playlist_grid')

    def test_invalid_tempo_segments_warn_without_discarding_the_library(self):
        cases = (
            '<TEMPO Inizio="0" Bpm="120" Metro="3/4" Battito="1"/>',
            '<TEMPO Inizio="0" Bpm="120" Metro="4/4" Battito="5"/>',
            '<TEMPO Inizio="0" Bpm="0" Metro="4/4" Battito="1"/>',
            '<TEMPO Inizio="1" Bpm="120" Metro="4/4" Battito="1"/>'
            '<TEMPO Inizio="0" Bpm="120" Metro="4/4" Battito="1"/>',
            '<TEMPO Inizio="0" Bpm="120" Metro="4/4" Battito="1"/>'
            '<TEMPO Inizio="0.7" Bpm="120" Metro="4/4" Battito="2"/>')
        for anchors in cases:
            with self.subTest(anchors=anchors):
                path = self.write('tempo.xml', '<DJ_PLAYLISTS><COLLECTION><TRACK TrackID="1" Location="missing.wav">' +
                                  anchors + '</TRACK></COLLECTION><PLAYLISTS/></DJ_PLAYLISTS>')
                library = read_playlist_file(path)
                self.assertEqual((library.tracks['1'].grid, library.tracks['1'].grid_state), ('', 'unsupported'))
                self.assert_warns(library, 'playlist_grid')

    def test_a_playlist_entry_without_a_key_is_refused(self):
        path = self.write('bad.xml', '<DJ_PLAYLISTS><COLLECTION/><PLAYLISTS><NODE Type="1" Name="Set">'
                          '<TRACK/></NODE></PLAYLISTS></DJ_PLAYLISTS>')
        with self.assertRaisesRegex(SyncError, 'no track key'):
            read_playlist_file(path)

    def test_color_numbers_and_grouping_are_read(self):
        path = self.write('fields.xml', '''<?xml version="1.0" encoding="UTF-8"?>
<DJ_PLAYLISTS Version="1.0.0"><COLLECTION Entries="3">
<TRACK TrackID="1" Name="A" Colour="0xff007f" TrackNumber="4" DiscNumber="2" Grouping="Warmup"/>
<TRACK TrackID="2" Name="B" Colour="0x123456" TrackNumber="0" DiscNumber="0"/>
<TRACK TrackID="3" Name="C" Colour="bogus"/>
</COLLECTION><PLAYLISTS><NODE Type="0" Name="ROOT" Count="0"/></PLAYLISTS></DJ_PLAYLISTS>''')
        tracks = read_playlist_file(path).tracks
        fields = [(t.color, t.color_rgb, t.track_number, t.disc_number, t.grouping) for t in tracks.values()]
        self.assertEqual(fields, [('Pink', 'FF007F', '4', '2', 'Warmup'), ('', '123456', '', '', ''),
                                  ('', '', '', '', '')])

    def test_white_and_black_mean_no_colour(self):
        cases = (('0xFFFFFF', ''), ('ffffff', ''), ('0x000000', ''), ('000000', ''), ('0xff007f', 'FF007F'),
                 ('bogus', ''), (None, ''))
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(_colour_rgb(value), expected)


class MusicXML(Temp):
    def setUp(self):
        super().setUp()
        self.first = make_wav(self.tmp / 'Cut 1.wav')
        self.second = make_wav(self.tmp / 'Cut 2.wav')
        self.path = self.tmp / 'Music.xml'
        export(self.path, self.first, self.second)

    def test_metadata_hierarchy_order_smart_rules_and_missing_files(self):
        before = self.path.read_bytes()
        library = read_music_xml(self.path)
        folder, playlist, smart = library.playlists
        self.assertTrue(folder.folder)
        self.assertEqual(playlist.parent, folder.id)
        self.assertEqual([library.tracks[key].path for key in playlist.tracks],
                         [str(self.first), str(self.second), str(self.tmp / 'missing.wav')])
        track = library.tracks[playlist.tracks[0]]
        self.assertEqual((track.bpm, track.duration, track.rating, track.play_count), (124, 4, .8, 3))
        self.assertTrue(smart.smart)
        self.assertEqual(smart.native_rules['source'], 'apple_music')
        self.assertEqual(library.tracks[smart.tracks[-1]].path, '')
        self.assert_warns(library, 'playlist_missing')
        self.assertEqual(read_music_xml(self.path), library)
        self.assertEqual(self.path.read_bytes(), before)

    def test_a_reused_track_id_at_a_new_path_is_a_different_track(self):
        original = read_music_xml(self.path).playlists[1].tracks
        copy = self.tmp / 'Exact byte copy.wav'
        shutil.copyfile(self.second, copy)
        export(self.path, copy, self.second, reverse=True)
        library = read_music_xml(self.path)
        second, replaced = library.playlists[1].tracks
        self.assertEqual(second, original[1])
        self.assertNotIn(replaced, original)
        self.assertEqual(library.tracks[replaced].path, str(copy))

    def test_invalid_documents_are_refused(self):
        payloads = (
            b'not xml', b'<OTHER/>',
            b'<?xml version="1.0"?><plist><dict><key>Tracks</key><array/></dict></plist>',
            b'<!DOCTYPE plist [<!ENTITY x "expanded">]>'
            b'<plist><dict><key>Tracks</key><string>&x;</string></dict></plist>',
            b'<plist><dict><key>Tracks</key><dict/><key>Tracks</key><dict/></dict></plist>')
        for payload in payloads:
            with self.subTest(payload=payload):
                self.path.write_bytes(payload)
                with self.assertRaises(SyncError):
                    read_music_xml(self.path)

    def test_a_huge_number_is_a_sync_error(self):
        self.path.write_bytes(self.path.read_bytes().replace(
            b'<integer>124</integer>', b'<integer>' + b'9' * 400 + b'</integer>'))
        with self.assertRaises(SyncError):
            read_music_xml(self.path)

    def test_invalid_smart_rules_and_folder_cycles_are_refused(self):
        document = export(self.path, self.first, self.second)
        document['Playlists'][2]['Smart Info'] = 'not binary rules'
        self.path.write_bytes(plistlib.dumps(document))
        with self.assertRaisesRegex(SyncError, 'smart'):
            read_music_xml(self.path)
        document = export(self.path, self.first, self.second)
        document['Playlists'][0]['Parent Persistent ID'] = 'SET'
        self.path.write_bytes(plistlib.dumps(document))
        with self.assertRaisesRegex(SyncError, 'cycle'):
            read_music_xml(self.path)


class ReadAny(Temp):
    def test_read_any_picks_the_reader(self):
        audio = make_wav(self.tmp / 'one.wav')
        m3u = self.write('Set.M3U8', 'one.wav\n')
        rekordbox = self.write('rekordbox.xml', XML)
        music = self.tmp / 'Music.xml'
        export(music, audio, make_wav(self.tmp / 'two.wav'))
        self.assertEqual(read_any(m3u), read_playlist_file(m3u))
        self.assertEqual(read_any(rekordbox), read_playlist_file(rekordbox))
        self.assertEqual(read_any(music), read_music_xml(music))

    def test_read_any_refuses_another_xml(self):
        for name, text in (('other.xml', '<OTHER/>'), ('broken.xml', 'not xml'), ('empty.xml', ''),
                           ('set.txt', 'song.wav')):
            with self.subTest(name=name):
                with self.assertRaises(SyncError) as caught:
                    read_any(self.write(name, text))
                self.assertEqual(str(caught.exception), UNREADABLE)

    def test_read_any_refuses_a_named_pipe_without_opening_it(self):
        pipe = self.tmp / 'pipe.xml'
        os.mkfifo(pipe)

        def expired(*args):
            raise AssertionError('read_any blocked on a named pipe')

        previous = signal.signal(signal.SIGALRM, expired)
        self.addCleanup(signal.signal, signal.SIGALRM, previous)
        signal.alarm(5)
        self.addCleanup(signal.alarm, 0)
        with self.assertRaises(SyncError) as caught:
            read_any(pipe)
        self.assertEqual(str(caught.exception), UNREADABLE)

    def test_read_any_says_when_an_xml_file_could_not_be_opened(self):
        locked = self.write('locked.xml', XML)
        locked.chmod(0)
        for name in ('missing.xml', 'locked.xml'):
            with self.subTest(name=name):
                with self.assertRaises(SyncError) as caught:
                    read_any(self.tmp / name)
                self.assertEqual(str(caught.exception), f"{name} couldn't be opened. Check that it exists "
                                 'and that Cloud9Music may read it, then try again.')

    def test_read_any_refuses_entity_declarations_before_parsing(self):
        path = self.write('bomb.xml', '<!DOCTYPE a [<!ENTITY x "expanded">]><a b="&x;"/>')
        with self.assertRaisesRegex(SyncError, 'entity declarations'):
            read_any(path)


class CloudOnly(Temp):
    def setUp(self):
        super().setUp()
        self.cloud = set()
        real_stat, real_open = os.stat, io.open

        def stat(path, *args, **kwargs):
            info = real_stat(path, *args, **kwargs)
            if isinstance(path, int) or os.fspath(path) not in self.cloud:
                return info
            values = {name: getattr(info, name) for name in dir(info) if name.startswith('st_')}
            return SimpleNamespace(**{**values, 'st_flags': 0x40000000})

        def opener(file, *args, **kwargs):
            if not isinstance(file, int) and os.fspath(file) in self.cloud:
                raise AssertionError(f'opened a cloud-only file: {file}')
            return real_open(file, *args, **kwargs)

        def load(path, *args, **kwargs):
            raise AssertionError(f'mutagen opened: {path}')

        for target, name, replacement in ((os, 'stat', stat), (io, 'open', opener), ('builtins', 'open', opener),
                                          (mutagen, 'File', load)):
            patcher = (mock.patch(f'{target}.{name}', replacement) if isinstance(target, str)
                       else mock.patch.object(target, name, replacement))
            patcher.start()
            self.addCleanup(patcher.stop)

    def cloud_file(self, relative, data=b'audio'):
        path = self.tmp / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        self.cloud.add(str(path))
        return path

    def test_cloud_only_files_are_never_opened(self):
        with mock.patch.object(Path, 'home', return_value=self.tmp):
            local = self.cloud_file('Music/local.mp3')
            placeholder = self.cloud_file('Dropbox/contents_1/a.mp3')
            analysed = self.tmp / 'analysed.wav'
            make_wav(analysed)
            self.cloud_file('share/ANLZ0000.DAT')
            source = self.tmp / 'source.db'
            connection = sqlite3.connect(source)
            with connection:
                connection.executescript('''
                    create table djmdContent(ID text, FolderPath text, AnalysisDataPath text, ServiceID int,
                                             FileSize int, Length int);
                    create table djmdPlaylist(ID text, ParentID text, Name text, Attribute int);
                    create table djmdCue(ContentID text);
                    create table djmdSongPlaylist(PlaylistID text, ContentID text);
                ''')
                connection.executemany('insert into djmdContent values(?,?,?,?,?,?)', [
                    ('1', str(local), None, 0, 5, 200),
                    ('2', '/contents_1/a.mp3', None, 2, 99, 200),
                    ('3', str(analysed), '/ANLZ0000.DAT', 0, 5, 200)])
            connection.close()
            library = read_library(source, self.tmp / 'work')
            self.assertEqual([(t.path, t.availability) for t in library.tracks.values()],
                             [(str(local), 'not_downloaded'), (str(placeholder), 'not_downloaded'),
                              (str(analysed), 'local')])
            self.assertEqual([w['code'] for w in library.warnings if w['track'] == '3'], ['missing_grid'])
            m3u = self.write('Set.m3u8', f'{local}\n{placeholder}\n')
            self.assertEqual(len(read_any(m3u).tracks), 2)

    def test_a_cloud_only_rekordbox_database_is_never_opened_or_copied(self):
        source = self.cloud_file('master.db', b'database')
        with self.assertRaises(SyncError) as caught:
            read_library(source, self.tmp / 'work')
        self.assertEqual(str(caught.exception), 'master.db is in the cloud, not on this Mac. '
                         'Make it available offline, then try again.')
        self.assertEqual(list((self.tmp / 'work').glob('*')), [])

    def test_a_cloud_only_playlist_file_is_refused_without_opening_it(self):
        cases = ((read_playlist_file, 'Set.m3u8'), (read_playlist_file, 'rekordbox.xml'),
                 (read_music_xml, 'Music.xml'), (read_any, 'Other.m3u'), (read_any, 'Other.xml'))
        for reader, name in cases:
            with self.subTest(reader=reader.__name__, name=name):
                with self.assertRaises(SyncError) as caught:
                    reader(self.cloud_file(name))
                self.assertEqual(str(caught.exception), f'{name} is in the cloud, not on this Mac. '
                                 'Make it available offline, then try again.')


if __name__ == '__main__':
    unittest.main()
