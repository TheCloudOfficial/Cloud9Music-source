"""libsync.engine: cue edits another app makes while a sync or an Undo is working on the same song.

Run: .venv/bin/python -m unittest tests.test_libsync_edits_during
"""
import contextlib
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

from mutagen.id3 import TIT2
from mutagen.wave import WAVE

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from libsync import safety, tags as tags_module  # noqa: E402
from libsync.engine import Engine  # noqa: E402
from libsync.model import Cue, Track  # noqa: E402
from libsync.safety import SyncError  # noqa: E402
from libsync.sources import ListSource  # noqa: E402
from libsync.tags import build_tags, read_tags, write_tags  # noqa: E402
from tests.libsync_helpers import barrier, make_audio  # noqa: E402
from tests import test_libsync_recovery as recovery  # noqa: E402

FORMATS = ('wav', 'mp3', 'm4a') if shutil.which('ffmpeg') else ('wav',)
MINE, _ = build_tags(Track('x', '', cues=[Cue(1234, slot=5, label='New')]), {})


class EditCase(recovery.RecoveryCase):
    def fresh(self, suffix='wav'):
        self.tearDown()
        self.doCleanups()
        self.setUp()
        if suffix != 'wav':
            for number, song in enumerate(self.songs[:2]):
                self.songs[number] = make_audio(song.with_suffix(f'.{suffix}'))
                song.unlink()
                self.rekordbox('update djmdContent set FolderPath=? where ID=?', str(self.songs[number]),
                               str(number + 1))
            write_tags(self.songs[0], build_tags(Track('x', '', cues=[Cue(900, slot=2)]), {})[0])
        self.old_tags = [read_tags(song) for song in self.songs]

    def edit_once(self, moment, change):
        """Run a change on the first song: while its copy is tagged, or just before or after the swap."""
        song, real, calls = self.songs[0], safety.swap_files, []

        def once():
            if not calls:
                calls.append(1)
                change(song)

        def process_check():
            if moment == 'while tagged' and list(song.parent.glob(f'.~c9-*-0000000{song.suffix}')):
                once()

        def replace(source, target):
            if moment == 'before the swap' and target == song:
                once()
            real(source, target)
            if moment == 'after the swap' and target == song:
                once()

        self.addCleanup(lambda: self.assertEqual(calls, [1]))
        self.patch('libsync.engine.APPS_CHECK_SECONDS', 0)
        return self.engine(process_check), mock.patch.object(safety, 'swap_files', replace)

    def assertEditKept(self):
        self.assertEqual([read_tags(song) for song in self.songs], [MINE, *self.old_tags[1:]])
        self.assertEqual((self.root.read_bytes(), self.audio_files()), (self.before, sorted(self.songs)))

    def assertListed(self, kept):
        self.assertEqual([(entry['kind'], entry['path']) for entry in kept], [('song', str(self.songs[0]))])
        self.assertIn('changed after the sync', kept[0]['message'])

    def assertCanBeLeft(self, ident):
        engine = self.engine()
        with self.assertRaises(SyncError) as caught:
            engine.restore(ident)
        self.assertTrue(caught.exception.can_keep)
        self.assertListed(caught.exception.kept)
        self.assertListed(engine.restore(ident, keep_changes=True)['kept'])
        self.assertEditKept()
        self.assertEqual(engine.pending_recovery(), [])
        source = ListSource('New', [{'path': str(self.songs[2]), 'title': 'Three'}])
        self.sync(engine, source=source)


class CueEdits(EditCase):
    def test_one_made_before_the_swap_survives_the_rollback_and_the_undo(self):
        for suffix in FORMATS:
            for moment in ('while tagged', 'before the swap'):
                with self.subTest(format=suffix, moment=moment):
                    self.fresh(suffix)
                    engine, patched = self.edit_once(moment, lambda song: write_tags(song, MINE))
                    ident = engine.preview(self.settings, None)['id']
                    with patched, self.assertRaises(SyncError) as caught:
                        engine.apply(ident, tags=True)
                    self.assertNotIn('were put back', str(caught.exception))
                    self.assertListed(caught.exception.kept)
                    self.assertEditKept()
                    self.assertCanBeLeft(ident)

    def test_one_made_after_the_swap_survives_an_undo(self):
        for suffix in FORMATS:
            with self.subTest(format=suffix):
                self.fresh(suffix)
                engine, patched = self.edit_once('after the swap', lambda song: write_tags(song, MINE))
                with patched:
                    ident = self.sync(engine)['id']
                self.assertEqual(read_tags(self.songs[0]), MINE)
                self.assertCanBeLeft(ident)

    def test_one_made_after_the_swap_survives_a_rollback(self):
        for suffix in FORMATS:
            with self.subTest(format=suffix):
                self.fresh(suffix)
                engine, patched = self.edit_once('after the swap', lambda song: write_tags(song, MINE))
                ident = engine.preview(self.settings, None)['id']
                failing = mock.patch.object(Engine, '_install_database', side_effect=OSError('failed'))
                with patched, failing, self.assertRaises(SyncError) as caught:
                    engine.apply(ident, tags=True)
                self.assertListed(caught.exception.kept)
                self.assertEqual(read_tags(self.songs[0]), MINE)
                self.assertCanBeLeft(ident)

    def test_one_made_during_an_undo_survives_it(self):
        for suffix in FORMATS:
            for moment in ('while tagged', 'before the swap', 'after the swap'):
                with self.subTest(format=suffix, moment=moment):
                    self.fresh(suffix)
                    ident = self.sync(self.engine())['id']
                    engine, patched = self.edit_once(moment, lambda song: write_tags(song, MINE))
                    with patched:
                        engine.restore(ident, keep_changes=True)
                    self.assertEditKept()


class LibraryEdits(EditCase):
    """Another program writes to the Serato library in the instant before or after the new one takes its place."""
    def at_the_swap(self, moment, change):
        real, calls = safety.swap_files, []

        def once():
            if not calls:
                calls.append(1)
                change()

        def replace(source, target):
            if target == self.root and moment == 'before':
                once()
            real(source, target)
            if target == self.root and moment == 'after':
                once()

        self.addCleanup(lambda: self.assertEqual(calls, [1]))
        return mock.patch.object(safety, 'swap_files', replace)

    def edit(self):
        self.serato('update space set revision=99')
        self.edited = self.root.read_bytes()

    def assertLibraryKept(self):
        self.assertEqual(self.root.read_bytes(), self.edited)
        self.assertEqual([path.name for path in self.root.parent.iterdir()], ['root.sqlite'])

    def assertLibraryCanBeLeft(self, ident):
        engine = self.engine()
        with self.assertRaisesRegex(SyncError, 'would lose those newer edits') as caught:
            engine.restore(ident)
        self.assertEqual([entry['kind'] for entry in caught.exception.kept], ['library'])
        self.assertEqual(engine.restore(ident, keep_changes=True)['status'], 'partly_restored')
        self.assertLibraryKept()
        self.assertEqual([read_tags(song) for song in self.songs], self.old_tags)
        self.assertEqual(engine.pending_recovery(), [])

    def test_one_made_after_the_swap_survives_the_rollback_and_the_undo(self):
        self.fresh()
        ident = self.engine().preview(self.settings, None)['id']
        with self.at_the_swap('after', self.edit), self.assertRaises(SyncError) as caught:
            self.engine().apply(ident, tags=True)
        self.assertNotIn('were put back', str(caught.exception))
        self.assertLibraryKept()
        self.assertLibraryCanBeLeft(ident)

    def test_one_made_just_before_the_swap_stops_the_sync(self):
        self.fresh()
        ident = self.engine().preview(self.settings, None)['id']
        with self.at_the_swap('before', self.edit), self.assertRaisesRegex(SyncError, 'library changed while'):
            self.engine().apply(ident, tags=True)
        self.assertLibraryKept()
        self.assertEqual([read_tags(song) for song in self.songs], self.old_tags)
        self.assertEqual(self.engine().pending_recovery(), [])

    def test_one_made_during_an_undo_survives_it(self):
        for moment in ('before', 'after'):
            with self.subTest(moment=moment):
                self.fresh()
                ident = self.sync(self.engine())['id']
                with self.at_the_swap(moment, self.edit), self.assertRaises(SyncError):
                    self.engine().restore(ident)
                self.assertLibraryKept()
                self.assertLibraryCanBeLeft(ident)

    def test_a_program_that_starts_writing_just_before_the_swap_keeps_its_library(self):
        self.fresh()
        ident = self.engine().preview(self.settings, None)['id']
        unsaved = Path(f'{self.root}-journal')
        with self.at_the_swap('before', lambda: unsaved.write_bytes(b'unsaved')):
            with self.assertRaisesRegex(SyncError, 'library changed while'):
                self.engine().apply(ident, tags=True)
        self.assertEqual((self.root.read_bytes(), unsaved.read_bytes()), (self.before, b'unsaved'))
        self.assertEqual([read_tags(song) for song in self.songs], self.old_tags)
        self.assertEqual(self.engine().pending_recovery(), [])


@unittest.skipUnless(sys.platform == 'darwin', 'locks are set with the macOS tools')
class EditedAndLocked(EditCase):
    """A song is edited and locked at once, after an Undo last looked at it and before its copy is made."""
    LOCKS = {'locked': (['chflags', 'uchg'], 'is locked'), 'write-protected': (['chmod', '444'], "isn't allowed"),
             'unreadable': (['chmod', '000'], "isn't allowed")}

    def set_cues(self, song):
        write_tags(song, MINE)

    def set_title(self, song):
        audio = WAVE(song)
        audio.tags.add(TIT2(encoding=3, text='Mine'))
        audio.save()

    @contextlib.contextmanager
    def edited(self, index, change, command):
        self.fresh()
        ident = self.sync(self.engine())['id']
        song, real, calls = self.songs[index], tags_module.clone_file, []
        with contextlib.ExitStack() as stack:
            def clone(source, target):
                if Path(source) == song and not calls:
                    calls.append(1)
                    change(song)
                    stack.enter_context(barrier(song, command))
                real(source, target)

            stack.enter_context(mock.patch.object(tags_module, 'clone_file', clone))
            yield ident
        self.assertEqual(calls, [1])

    def test_it_can_be_left(self):
        for keep in (False, True):
            for index in (0, 1):
                for name, (command, reason) in self.LOCKS.items():
                    for change in (self.set_cues, self.set_title):
                        with self.subTest(keep=keep, index=index, lock=name, change=change.__name__):
                            self.check(keep, index, name, command, reason, change)

    def check(self, keep, index, name, command, reason, change):
        with self.edited(index, change, command) as ident:
            if keep:
                kept = self.engine().restore(ident, keep_changes=True)['kept']
            else:
                with self.assertRaises(SyncError) as caught:
                    self.engine().restore(ident)
                self.assertTrue(caught.exception.can_keep)
                kept = caught.exception.kept
                if index == 1 and name != 'unreadable':
                    self.assertEqual(self.journal(ident)['status'], 'complete')
            self.assertEqual([entry['path'] for entry in kept], [str(self.songs[index])])
            cues = change == self.set_cues
            self.assertRegex(kept[0]['message'],
                             'changed after the sync' if cues and name != 'unreadable' else f'{reason}.*use Undo again')
            self.engine().restore(ident, keep_changes=True)
            self.assertEqual(self.engine().pending_recovery(), [])
        kept = self.engine().restore(ident, keep_changes=True)['kept']
        self.assertEqual(len(kept), int(cues))
        expected = list(self.old_tags)
        if cues:
            expected[index] = MINE
        else:
            self.assertEqual(str(WAVE(self.songs[index]).tags['TIT2']), 'Mine')
        self.assertEqual([read_tags(song) for song in self.songs], expected)
        self.assertEqual((self.root.read_bytes(), self.audio_files()), (self.before, sorted(self.songs)))


if __name__ == '__main__':
    unittest.main()
