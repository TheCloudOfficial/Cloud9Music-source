"""libsync.tags: Serato markers, beat grids and tempo maps inside music files.

Run: .venv/bin/python -m unittest tests.test_libsync_tags
"""
import base64
import errno
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mutagen.aiff import AIFF  # noqa: E402
from mutagen.flac import FLAC  # noqa: E402
from mutagen.id3 import ID3, TIT2, TPE1, TYER  # noqa: E402
from mutagen.mp4 import MP4, MP4FreeForm  # noqa: E402
from mutagen.wave import WAVE  # noqa: E402

import seratotags  # noqa: E402
from libsync import tags as module  # noqa: E402
from libsync.model import Cue, Track  # noqa: E402
from libsync.safety import SyncError, file_stamp  # noqa: E402
from libsync.tags import (NAMES, build_tags, cue_entries, decode_markers, read_tags,  # noqa: E402
                          restore_tags, tempo_map, write_tags)
from tests.libsync_helpers import (FOLDER_BARRIERS, SONG_BARRIERS, audio_hash, barrier, make_audio,  # noqa: E402
                                   make_wav, needs_ffmpeg)

OLD_MAP = tempo_map(0.1, 100.0)


def track_with_beats(bpm, first, path='x.mp3', **fields):
    beats = [(first + i * 60 / bpm, i % 4 + 1, float(bpm)) for i in range(16)]
    return Track('a', path, beats=beats, **fields)


def variable_track(path='x.mp3'):
    return Track('a', path, beats=[(1., 1, 120.), (1.5, 2, 120.), (2., 3, 100.), (2.6, 4, 100.)])


class Temp(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)


class Markers(unittest.TestCase):
    def test_markers_have_independent_slots_and_legacy_m4a_data(self):
        track = Track('a', 'x.m4a', cues=[Cue(1000, slot=3, label='Drop', color=(255, 0, 0)),
                                          Cue(2000, 4000, slot=0, label='Loop')])
        tags, _ = build_tags(track, {})
        entries = decode_markers(tags['Serato Markers2'])
        cue = [x[1] for x in entries if x[0] == 'CUE'][0]
        loop = [x[1] for x in entries if x[0] == 'LOOP'][0]
        self.assertEqual(cue[:6], b'\0\3\0\0\3\xe8')
        self.assertEqual(loop[:10], b'\0\0\0\0\7\xd0\0\0\x0f\xa0')
        self.assertEqual(loop[18:], b'\0\0Loop\0')
        self.assertEqual(len(tags['Serato Markers_']), 318)
        self.assertEqual(tags['Serato Markers_'][:6], b'\x02\x05\0\0\0\x0e')

    def test_memory_cues_fill_gaps_and_overflow_is_reported(self):
        track = Track('a', 'x.mp3', cues=[Cue(i * 100, slot=i) for i in range(9)] + [Cue(9999)])
        tags, warnings = build_tags(track, {})
        self.assertEqual(len([e for e in decode_markers(tags['Serato Markers2']) if e[0] == 'CUE']), 8)
        self.assertTrue(any('capacity' in w for w in warnings))

    def test_variable_grid_preserves_beat_times(self):
        grid = build_tags(variable_track('x.wav'), {})[0]['Serato BeatGrid']
        self.assertGreaterEqual(struct.unpack('>I', grid[2:6])[0], 2)
        self.assertEqual(struct.unpack('>fI', grid[6:14]), (1, 2))
        last, bpm = struct.unpack('>ff', grid[-9:-1])
        self.assertAlmostEqual(last, 2, delta=0.001)
        self.assertEqual(bpm, 100)

    def test_preencoded_grid_has_same_payload(self):
        track = Track('a', 'x.wav')
        track.grid = base64.b64encode(b'\x01\0\0\0\0\x01' + struct.pack('>ff', 1., 120.) + b'\0').decode()
        tags, _ = build_tags(track, {})
        self.assertEqual(tags['Serato BeatGrid'][6:14], struct.pack('>ff', 1., 120.))

    def test_cue_losses_are_reported(self):
        hot = [Cue(start=1000 * i, slot=i) for i in range(8)]
        track = Track('a', 'x.mp3', cues=[*hot, Cue(start=0), Cue(start=99999), Cue(start=5, slot=9)])
        losses = []
        build_tags(track, {}, losses=losses)
        self.assertEqual(sorted(set(losses)), [
            ('hot_cues', 'Serato has 8 hot cues; extra hot cues were not written'),
            ('memory_cues', 'Memory cue merged into the hot cue at the same position'),
            ('memory_cues', 'No free hot cue slot for a memory cue')])

    def test_track_color(self):
        cues = [Cue(start=0, slot=0)]
        for track, color in ((Track('a', 'x.mp3', color_rgb='FF007F', cues=cues), b'\0\xff\x00\x7f'),
                             (Track('a', 'x.mp3', color='Green', cues=cues), b'\0\x00\xff\x00'),
                             (Track('a', 'x.mp3', color_rgb='FF007F'), b'\0\xff\x00\x7f'),
                             (Track('a', 'x.mp3', cues=cues), b'\0\xff\xff\xff')):
            new, _ = build_tags(track, {})
            self.assertIn(('COLOR', color), decode_markers(new['Serato Markers2']))

    def test_color_lost_to_a_legacy_only_file_is_reported(self):
        losses = []
        new, _ = build_tags(Track('a', 'x.mp3', color_rgb='FF007F'), {'Serato Markers_': b'legacy'}, losses=losses)
        self.assertNotIn('Serato Markers2', new)
        self.assertEqual(losses, [('color', 'Track color was not written to a file that has only legacy'
                                            ' Serato cue tags')])
        quiet = []
        build_tags(Track('a', 'x.mp3'), {'Serato Markers_': b'legacy'}, losses=quiet)
        self.assertEqual(quiet, [])

    def test_cue_entries_come_from_either_marker_tag(self):
        tags, _ = build_tags(Track('a', '', cues=[Cue(500, slot=0), Cue(1000, 2000, label='Loop')]), {})
        self.assertEqual([kind for kind, _ in cue_entries(tags)], ['CUE', 'LOOP'])
        self.assertTrue(cue_entries({'Serato Markers_': tags['Serato Markers_']}))
        self.assertEqual(cue_entries({}), [])
        self.assertEqual(cue_entries({'Serato Markers_': b'\x02\x05' + bytes(3) + b'\x01' + b'\x7f' * 22}), [])


class TempoMap(unittest.TestCase):
    def test_tempo_map_matches_the_one_the_app_writes(self):
        for first, bpm in ((0.0, 128.0), (0.123456, 87.5), (31.9, 174.03)):
            self.assertEqual(tempo_map(first, bpm), seratotags.tempo_map(first, bpm))

    def test_one_tempo_grid_rewrites_an_existing_tempo_map(self):
        new, _ = build_tags(track_with_beats(bpm=128, first=0.5), {'Serato Tempo Map': OLD_MAP})
        self.assertEqual(new['Serato Tempo Map'], tempo_map(0.5, 128.0))

    def test_a_stale_tempo_map_beside_a_matching_grid_counts_as_a_grid_update(self):
        track = track_with_beats(bpm=128, first=0.5)
        grid = build_tags(track, {})[0]['Serato BeatGrid']
        plan = {}
        new, _ = build_tags(track, {'Serato BeatGrid': grid, 'Serato Tempo Map': OLD_MAP}, grid_plan=plan)
        self.assertEqual(new['Serato Tempo Map'], tempo_map(0.5, 128.0))
        self.assertEqual(plan['grid_updates'], 1)

    def test_a_tempo_map_that_matches_the_grid_in_float32_is_kept(self):
        for first, bpm in ((0.123456, 128.0), (0.5, 128.03), (0.123, 87.5)):
            with self.subTest(first=first, bpm=bpm):
                track = track_with_beats(bpm=bpm, first=first)
                old = {'Serato BeatGrid': build_tags(track, {})[0]['Serato BeatGrid'],
                       'Serato Tempo Map': tempo_map(first, bpm)}
                plan = {}
                new, _ = build_tags(track, old, grid_plan=plan)
                self.assertEqual(new, old)
                self.assertEqual(plan['grid_updates'], 0)

    def test_a_tempo_map_that_differs_from_the_grid_is_rewritten(self):
        track = track_with_beats(bpm=128.03, first=0.123)
        grid = build_tags(track, {})[0]['Serato BeatGrid']
        for stale in (tempo_map(0.124, 128.03), tempo_map(0.123, 128.04), tempo_map(0.123, 1e300),
                      tempo_map(0.123, 128.03) + b'extra', b'short'):
            with self.subTest(stale=stale):
                plan = {}
                new, _ = build_tags(track, {'Serato BeatGrid': grid, 'Serato Tempo Map': stale}, grid_plan=plan)
                self.assertEqual(new['Serato Tempo Map'], tempo_map(*struct.unpack_from('>ff', grid, 6)))
                self.assertEqual(plan['grid_updates'], 1)

    def test_a_grid_with_tempo_changes_removes_the_tempo_map(self):
        new, _ = build_tags(variable_track(), {'Serato Tempo Map': OLD_MAP})
        self.assertIn('Serato BeatGrid', new)
        self.assertNotIn('Serato Tempo Map', new)

    def test_a_kept_or_locked_grid_leaves_the_tempo_map_alone(self):
        locked = build_tags(variable_track(), {}, lock_variable_grids=True)[0]['Serato Markers2']
        unsupported = track_with_beats(bpm=128, first=0.5, grid_state='unsupported')
        cases = ((track_with_beats(bpm=128, first=0.5), {'Serato Markers2': locked}, {}),
                 (track_with_beats(bpm=128, first=0.5), {}, {'database_locked': True}),
                 (unsupported, {}, {}),
                 (Track('a', 'x.mp3'), {}, {}))
        for track, old, options in cases:
            new, _ = build_tags(track, {**old, 'Serato Tempo Map': OLD_MAP}, **options)
            self.assertEqual(new['Serato Tempo Map'], OLD_MAP)

    def test_a_file_without_a_tempo_map_does_not_get_one(self):
        for track in (track_with_beats(bpm=128, first=0.5), variable_track()):
            self.assertNotIn('Serato Tempo Map', build_tags(track, {})[0])


class Files(Temp):
    def test_tag_write_refuses_a_changed_open_target(self):
        path = make_wav(self.tmp / 'song.wav')
        expected = file_stamp(path)
        path.write_bytes(b'newer user file')
        with self.assertRaisesRegex(SyncError, 'changed'):
            write_tags(path, {}, expected)
        self.assertEqual(path.read_bytes(), b'newer user file')

    def test_a_write_replaces_the_song_and_leaves_no_copy(self):
        path = make_wav(self.tmp / 'song.wav')
        inode, seen = path.stat().st_ino, []
        write_tags(path, {'Serato BeatGrid': b'grid'},
                   before_replace=lambda: seen.extend(entry.name for entry in self.tmp.iterdir()))
        self.assertNotEqual(path.stat().st_ino, inode)
        self.assertEqual([name[:5] for name in sorted(seen)], ['.~c9-', 'song.'])
        self.assertEqual(list(self.tmp.iterdir()), [path])

    def test_a_failed_write_leaves_the_song_and_no_copy(self):
        path = make_wav(self.tmp / 'song.wav')
        before = file_stamp(path)
        for name in ('clone_file', '_write_tags', 'replace_unchanged'):
            with self.subTest(step=name), mock.patch.object(module, name, side_effect=OSError('failed')):
                with self.assertRaises(OSError):
                    write_tags(path, {'Serato BeatGrid': b'grid'})
            self.assertEqual(file_stamp(path), before)
            self.assertEqual(list(self.tmp.iterdir()), [path])

    def test_a_song_edited_while_its_copy_is_written_is_kept(self):
        path = make_wav(self.tmp / 'song.wav')
        with self.assertRaisesRegex(SyncError, 'changed'):
            write_tags(path, {'Serato BeatGrid': b'grid'}, before_replace=lambda: path.write_bytes(b'mine'))
        self.assertEqual(path.read_bytes(), b'mine')
        self.assertEqual(list(self.tmp.iterdir()), [path])

    def test_a_link_stays_a_link(self):
        path = make_wav(self.tmp / 'song.wav')
        link = self.tmp / 'link.wav'
        link.symlink_to(path)
        write_tags(link, {'Serato BeatGrid': b'grid'})
        self.assertTrue(link.is_symlink())
        self.assertEqual(read_tags(path), {'Serato BeatGrid': b'grid'})

    def test_a_song_that_went_to_the_cloud_is_never_opened(self):
        path = make_wav(self.tmp / 'song.wav')
        with mock.patch.object(module, 'cloud_only', return_value=True), \
                mock.patch.object(module, 'clone_file') as clone:
            with self.assertRaisesRegex(SyncError, 'in the cloud, not on this Mac'):
                write_tags(path, {})
        clone.assert_not_called()

    @unittest.skipUnless(sys.platform == 'darwin', 'macOS file locks')
    def test_a_song_that_cannot_be_changed_says_why_and_leaves_no_copy(self):
        path = make_wav(self.tmp / 'song.wav')
        os.chflags(path, 2)
        with self.assertRaisesRegex(SyncError, 'locked.*Get Info'):
            write_tags(path, {})
        os.chflags(path, 0)
        for change, undo in ((['+a', 'everyone deny delete'], ['-N']), (['444'], ['644'])):
            with self.subTest(change=change):
                subprocess.run(['/bin/chmod', *change, path], check=True)
                with self.assertRaisesRegex(SyncError, "isn't allowed to change"):
                    write_tags(path, {'Serato BeatGrid': b'grid'})
                subprocess.run(['/bin/chmod', *undo, path], check=True)
                self.assertEqual(list(self.tmp.iterdir()), [path])
        self.tmp.chmod(0o500)
        self.addCleanup(self.tmp.chmod, 0o700)
        with self.assertRaisesRegex(SyncError, "isn't allowed to change"):
            write_tags(path, {'Serato BeatGrid': b'grid'})

    def test_no_copy_is_left_when_the_song_or_its_folder_forbids_the_write(self):
        path = make_wav(self.tmp / 'song.wav')
        before = path.read_bytes()
        for target, commands in ((path, SONG_BARRIERS), (self.tmp, FOLDER_BARRIERS)):
            for command in commands:
                with self.subTest(target=target.name, command=command):
                    with barrier(target, command), self.assertRaisesRegex(SyncError, 'In Finder, .*then try again'):
                        write_tags(path, {'Serato BeatGrid': b'grid'})
                    self.assertEqual(list(self.tmp.iterdir()), [path])
                    self.assertEqual(path.read_bytes(), before)

    def test_a_full_disk_is_named_even_through_mutagen(self):
        path = make_wav(self.tmp / 'song.wav')
        for error in (OSError(errno.ENOSPC, 'full'), module.MutagenError(OSError(errno.ENOSPC, 'full'))):
            with mock.patch.object(module, '_write_tags', side_effect=error):
                with self.assertRaisesRegex(SyncError, 'disk is full. Free some space on it, then try again.'):
                    write_tags(path, {})

    def test_wav_write_and_restore_preserve_audio_and_title(self):
        path = make_wav(self.tmp / 'sample.wav')
        audio = WAVE(path)
        audio.add_tags()
        audio.tags.add(TIT2(encoding=3, text=['Original']))
        audio.save()
        samples = path.read_bytes()[44:44 + 8820]
        old = read_tags(path)
        new, _ = build_tags(Track('a', str(path), cues=[Cue(100, slot=0)]), old)
        write_tags(path, new)
        self.assertEqual(read_tags(path)['Serato Markers2'], new['Serato Markers2'])
        self.assertEqual(str(WAVE(path).tags['TIT2']), 'Original')
        self.assertEqual(path.read_bytes()[44:44 + 8820], samples)
        restore_tags(path, old)
        self.assertEqual(read_tags(path), old)

    def test_mp3_preserves_an_unrelated_v24_multivalue_artist(self):
        path = self.tmp / 'synthetic.mp3'
        original = ID3()
        original.add(TPE1(encoding=3, text=['Artist A', 'Artist B']))
        original.save(path, v2_version=4)
        old = read_tags(path)
        tags, _ = build_tags(Track('a', str(path), cues=[Cue(100, slot=0)]), old)
        write_tags(path, tags)
        self.assertEqual(ID3(path).version, (2, 4, 0))
        self.assertEqual(list(ID3(path)['TPE1'].text), ['Artist A', 'Artist B'])
        restore_tags(path, old)
        self.assertEqual(list(ID3(path)['TPE1'].text), ['Artist A', 'Artist B'])

    @needs_ffmpeg
    def test_aiff_v23_tag_version_is_preserved(self):
        path = make_audio(self.tmp / 'synthetic.aiff', 0.1)
        audio = AIFF(path)
        audio.add_tags()
        audio.tags.add(TYER(encoding=0, text=['2020']))
        audio.save(v2_version=3)
        tags, _ = build_tags(Track('a', str(path), cues=[Cue(10, slot=0)]), read_tags(path))
        write_tags(path, tags)
        self.assertEqual(AIFF(path, translate=False).tags.version, (2, 3, 0))
        self.assertEqual(str(AIFF(path, translate=False).tags['TYER']), '2020')

    @needs_ffmpeg
    def test_every_container_round_trips_without_touching_audio(self):
        for extension in ('mp3', 'm4a', 'flac', 'aiff', 'wav'):
            with self.subTest(extension):
                path = make_audio(self.tmp / f'synthetic.{extension}')
                before, old = audio_hash(path), read_tags(path)
                track = Track('x', str(path), cues=[Cue(50, slot=0, label='A'), Cue(100, 200, label='Loop')],
                              beats=[(0., 1, 120.), (.5, 2, 120.)])
                tags, _ = build_tags(track, old)
                write_tags(path, tags)
                self.assertEqual(read_tags(path), tags)
                self.assertEqual(audio_hash(path), before)
                if extension == 'm4a':
                    for name in ('markers', 'markersv2', 'beatgrid'):
                        value = bytes(MP4(path).tags['----:com.serato.dj:' + name][0])
                        raw = base64.b64decode(value + b'=' * ((-len(value.replace(b'\n', b''))) % 4))
                        self.assertTrue(raw.startswith(b'application/octet-stream\0\0Serato '))
                restore_tags(path, old)
                self.assertEqual(read_tags(path), old)
                self.assertEqual(audio_hash(path), before)

    @needs_ffmpeg
    def test_write_then_restore_returns_the_same_payload_with_a_tempo_map(self):
        for extension in ('mp3', 'wav', 'aiff'):
            for track in (track_with_beats(bpm=128, first=0.5), variable_track()):
                with self.subTest(extension=extension, beats=len(track.beats)):
                    path = make_audio(self.tmp / f'map-{len(track.beats)}.{extension}')
                    original = {'Serato Tempo Map': OLD_MAP,
                                'Serato BeatGrid': seratotags.beatgrid_legacy(0.1, 100.0)}
                    write_tags(path, original)
                    before = audio_hash(path)
                    self.assertEqual(read_tags(path), original)
                    new, _ = build_tags(track, original)
                    write_tags(path, new)
                    self.assertEqual(read_tags(path), new)
                    restore_tags(path, original)
                    self.assertEqual(read_tags(path), original)
                    self.assertEqual(audio_hash(path), before)

    @needs_ffmpeg
    def test_unknown_tempo_map_in_flac_or_mp4_is_left_untouched(self):
        self.assertIn('Serato Tempo Map', NAMES)
        for extension, opener, key, value in (
                ('flac', FLAC, 'SERATO_TEMPO_MAP', ['kept']),
                ('m4a', MP4, '----:com.serato.dj:tempomap', [MP4FreeForm(b'kept')])):
            with self.subTest(extension):
                path = make_audio(self.tmp / f'other.{extension}')
                audio = opener(path)
                if audio.tags is None:
                    audio.add_tags()
                audio.tags[key] = value
                audio.save()
                old = read_tags(path)
                self.assertNotIn('Serato Tempo Map', old)
                new, _ = build_tags(track_with_beats(bpm=128, first=0.5, path=str(path)), old)
                write_tags(path, new)
                self.assertNotIn('Serato Tempo Map', new)
                kept = opener(path).tags[key][0]
                self.assertEqual(kept if extension == 'flac' else bytes(kept), value[0] if extension == 'flac'
                                 else b'kept')


if __name__ == '__main__':
    unittest.main()
