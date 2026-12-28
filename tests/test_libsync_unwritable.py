"""libsync.engine: undoing a sync when a song is locked, write-protected, unreadable or in a closed folder.

Run: .venv/bin/python -m unittest tests.test_libsync_unwritable
"""
import sys
import unittest
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from libsync.safety import SyncError  # noqa: E402
from libsync.sources import ListSource  # noqa: E402
from libsync.tags import write_tags  # noqa: E402
from tests.libsync_helpers import barrier  # noqa: E402
from tests import test_libsync_recovery as recovery  # noqa: E402


class UnwritableCase(recovery.RecoveryCase):
    """A song that can't be written, or that sits in a folder that can't be, never holds the rest back."""
    BARRIERS = {'locked': ('song', ['chflags', 'uchg'], 'is locked'),
                'write-protected': ('song', ['chmod', '444'], "isn't allowed"),
                'unreadable': ('song', ['chmod', '000'], "isn't allowed"),
                'access list': ('song', ['chmod', '+a', 'everyone deny write'], "isn't allowed"),
                'unreadable by access list': ('song', ['chmod', '+a', 'everyone deny read'], "isn't allowed"),
                'read-only folder': ('folder', ['chmod', '555'], "isn't allowed"),
                'locked folder': ('folder', ['chflags', 'uchg'], 'is locked'),
                'closed folder': ('folder', ['chmod', '000'], "isn't allowed")}

    def setUp(self):
        super().setUp()
        # Each song in a folder of its own, so a folder can stop one song alone.
        for number, song in enumerate(self.songs, 1):
            (self.tmp / song.stem).mkdir()
            self.songs[number - 1] = song.rename(self.tmp / song.stem / song.name)
            self.rekordbox('update djmdContent set FolderPath=? where ID=?', str(self.songs[number - 1]), str(number))

    def fresh(self, stage=None):
        self.tearDown()
        self.doCleanups()
        self.setUp()
        ident = self.engine().preview(self.settings, None)['id']
        self.crash(ident, stage) if stage else self.engine().apply(ident, tags=True)
        return ident

    def cases(self, stages=(None, 'before close'), indexes=(0, 1), **more):
        return [self.case(stage, name, index, **more)
                for stage in stages for name in self.BARRIERS for index in indexes]

    @contextmanager
    def case(self, stage, name, index, **more):
        """A sync that finished, or was cut off at a stage, and what to do to one of its songs."""
        what, command, reason = self.BARRIERS[name]
        with self.subTest(stage=stage, barrier=name, index=index, **more):
            ident = self.fresh(stage)
            song = self.songs[index]
            yield ident, index, song if what == 'song' else song.parent, command, reason

    def assertListed(self, kept, index, reason):
        self.assertEqual([(entry['kind'], entry['path']) for entry in kept], [('song', str(self.songs[index]))])
        self.assertRegex(kept[0]['message'], f'{reason}.*In Finder.*then use Undo again')
        self.assertNotIn('changed after the sync', kept[0]['message'])


@unittest.skipUnless(sys.platform == 'darwin', 'locks and access lists are set with the macOS tools')
class BeforeUndo(UnwritableCase):
    def test_it_is_found_before_anything_changes(self):
        for case in self.cases():
            with case as (ident, index, path, command, reason):
                engine, library, songs = self.engine(), self.root.read_bytes(), self.contents()
                status = self.journal(ident)['status']
                with barrier(path, command):
                    with self.assertRaises(SyncError) as caught:
                        engine.restore(ident)
                self.assertTrue(caught.exception.can_keep)
                self.assertListed(caught.exception.kept, index, reason)
                self.assertEqual((engine.status['can_keep'], engine.status['kept']), (True, caught.exception.kept))
                self.assertEqual((self.root.read_bytes(), self.contents()), (library, songs))
                self.assertEqual(self.journal(ident)['status'], status)
                engine.restore(ident)
                self.assertPutBack()

    def test_it_can_be_left_and_put_back_later(self):
        for case in self.cases():
            with case as (ident, index, path, command, reason):
                engine, synced = self.engine(), self.contents()
                with barrier(path, command):
                    result = engine.restore(ident, keep_changes=True)
                    self.assertEqual(result['status'], 'partly_restored')
                    self.assertListed(result['kept'], index, reason)
                    self.assertEqual(self.root.read_bytes(), self.before)
                    self.assertEqual(engine.pending_recovery(), [])
                    self.assertEqual(engine.history()[0]['kept'], result['kept'])
                    source = ListSource('New', [{'path': str(self.songs[2]), 'title': 'Three'}])
                    newer = self.sync(engine, source=source)
                    engine.restore(newer['id'])
                self.assertEqual(self.contents()[index], synced[index])
                self.assertEqual(self.contents()[1 - index], self.old[1 - index])
                self.assertEqual(engine.restore(ident)['kept'], [])
                self.assertPutBack()

    def test_a_copy_left_in_a_folder_that_is_closed_now(self):
        for stage in ('copy', 'undo copy'):
            for name in ('read-only folder', 'locked folder', 'closed folder'):
                with self.subTest(stage=stage, barrier=name):
                    ident = self.fresh(None if stage == 'undo copy' else stage)
                    if stage == 'undo copy':
                        self.crash(ident, stage, 'restore')
                    copy = next(self.tmp.glob('*/.~c9-*'))
                    index = [song.parent for song in self.songs].index(copy.parent)
                    _, command, reason = self.BARRIERS[name]
                    engine = self.engine()
                    with barrier(copy.parent, command):
                        with self.assertRaises(SyncError) as caught:
                            engine.restore(ident)
                        self.assertListed(caught.exception.kept, index, reason)
                        self.assertListed(engine.restore(ident, keep_changes=True)['kept'], index, reason)
                        self.assertEqual(engine.pending_recovery(), [])
                    engine.restore(ident)
                    self.assertPutBack()

    def test_a_song_the_sync_never_wrote_is_not_listed(self):
        # The second song: not reached yet, or about to be written. A closed folder hides which of the two it is.
        cases = [*self.cases(('copy',), (1,)), *(self.case('before write', name, 1) for name in self.BARRIERS
                                                 if name != 'closed folder')]
        for case in cases:
            with case as (ident, index, path, command, reason):
                with barrier(path, command):
                    self.assertEqual(self.engine().restore(ident)['kept'], [])
                self.assertPutBack()

    def test_a_song_that_is_missing_is_still_called_missing(self):
        ident = self.fresh()
        self.songs[0].unlink()
        with barrier(self.songs[0].parent, ['chmod', '555']), self.assertRaisesRegex(SyncError, "isn't there any more"):
            self.engine().restore(ident)

    def test_a_song_that_was_edited_and_then_locked_is_called_changed(self):
        ident = self.fresh()
        write_tags(self.songs[0], {})
        with barrier(self.songs[0], ['chflags', 'uchg']), self.assertRaisesRegex(SyncError, 'changed after the sync'):
            self.engine().restore(ident)


if __name__ == '__main__':
    unittest.main()
