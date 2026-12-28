"""libsync.engine: a Serato library that is locked or read-only, or that sits in a folder that is.

Run: .venv/bin/python -m unittest tests.test_libsync_unwritable_library
"""
import contextlib
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from libsync import engine as module  # noqa: E402
from libsync.engine import INSTALL_COPY, Engine  # noqa: E402
from libsync.safety import SyncError  # noqa: E402
from tests.libsync_helpers import barrier  # noqa: E402
from tests import test_libsync_recovery as recovery  # noqa: E402


@unittest.skipUnless(sys.platform == 'darwin', 'locks and access lists are set with the macOS tools')
class LibraryCase(recovery.RecoveryCase):
    BARRIERS = {'locked': ('file', ['chflags', 'uchg'], 'Your Serato library is locked'),
                'read-only': ('file', ['chmod', '444'], "isn't allowed"),
                'unreadable': ('file', ['chmod', '000'], "isn't allowed"),
                'access list': ('file', ['chmod', '+a', 'everyone deny write'], "isn't allowed"),
                'read-only folder': ('folder', ['chmod', '555'], "isn't allowed"),
                'locked folder': ('folder', ['chflags', 'uchg'], 'This folder is locked'),
                'folder access list': ('folder', ['chmod', '+a', 'everyone deny add_file'], "isn't allowed"),
                'closed folder': ('folder', ['chmod', '000'], "isn't allowed")}

    def fresh(self, stage=None):
        self.tearDown()
        self.doCleanups()
        self.setUp()
        ident = self.engine().preview(self.settings, None)['id']
        self.crash(ident, stage) if stage else self.engine().apply(ident, tags=True)
        return ident

    def path(self, what):
        return self.root if what == 'file' else self.root.parent

    def assertExplained(self, message, reason, what_next):
        self.assertRegex(message, f'{reason}.*In Finder.*, then {what_next}')
        self.assertNotIn('song', message)

    def assertListed(self, kept, reason):
        self.assertEqual([(entry['kind'], entry['path']) for entry in kept], [('library', str(self.root))])
        self.assertExplained(kept[0]['message'], reason, 'use Undo again')

    def assertPutBackLater(self, ident):
        self.assertEqual(self.engine().restore(ident)['kept'], [])
        self.assertPutBack()


class UndoOfOne(LibraryCase):
    def test_it_is_found_before_anything_changes_and_can_be_left(self):
        for stage in (None, 'before close'):
            for name, (what, command, reason) in self.BARRIERS.items():
                with self.subTest(stage=stage, barrier=name):
                    ident = self.fresh(stage)
                    engine, library, songs = self.engine(), self.root.read_bytes(), self.contents()
                    status = self.journal(ident)['status']
                    with barrier(self.path(what), command):
                        with self.assertRaises(SyncError) as caught:
                            engine.restore(ident)
                        self.assertTrue(caught.exception.can_keep)
                        self.assertListed(caught.exception.kept, reason)
                        self.assertEqual((self.contents(), self.journal(ident)['status']), (songs, status))
                        result = engine.restore(ident, keep_changes=True)
                        self.assertEqual(result['status'], 'partly_restored')
                        self.assertListed(result['kept'], reason)
                        self.assertEqual(engine.pending_recovery(), [])
                    self.assertEqual((self.root.read_bytes(), self.contents()), (library, self.old))
                    self.assertPutBackLater(ident)

    def test_one_that_becomes_so_during_the_undo_can_be_left(self):
        for moment in ('songs', 'install'):
            for keep in (True, False):
                for name, (what, command, reason) in self.BARRIERS.items():
                    with self.subTest(moment=moment, keep=keep, barrier=name):
                        ident = self.fresh()
                        with contextlib.ExitStack() as stack:
                            self.close_at(moment, what, command, stack)
                            if keep:
                                kept = self.engine().restore(ident, keep_changes=True)['kept']
                            else:
                                with self.assertRaises(SyncError) as caught:
                                    self.engine().restore(ident)
                                self.assertTrue(caught.exception.can_keep)
                                kept = caught.exception.kept
                            self.assertListed(kept, reason)
                            self.assertListed(self.engine().restore(ident, keep_changes=True)['kept'], reason)
                            self.assertEqual(self.engine().pending_recovery(), [])
                            self.assertEqual(self.contents(), self.old)
                        self.assertPutBackLater(ident)

    def close_at(self, moment, what, command, stack):
        name = 'require_same_songs' if moment == 'songs' else '_install_database'
        owner = module if moment == 'songs' else Engine
        real, calls = getattr(owner, name), []

        def close(*args):
            if not calls:
                calls.append(1)
                stack.enter_context(barrier(self.path(what), command))
            return real(*args)

        stack.enter_context(mock.patch.object(owner, name, close))

    def test_a_library_that_is_already_back_does_not_matter(self):
        for name, (what, command, reason) in self.BARRIERS.items():
            # What can't be read may still need putting back.
            if command[-1] == '000':
                continue
            with self.subTest(barrier=name):
                ident = self.fresh('before install')
                with barrier(self.path(what), command):
                    self.assertEqual(self.engine().restore(ident)['kept'], [])
                self.assertPutBack()

    def test_a_copy_left_in_a_folder_that_is_closed_now(self):
        for name, (what, command, reason) in self.BARRIERS.items():
            if what == 'file' or command[-1] == 'everyone deny add_file':
                continue
            with self.subTest(barrier=name):
                ident = self.fresh('before install')
                (self.root.parent / INSTALL_COPY).write_bytes(b'half')
                with barrier(self.path(what), command):
                    with self.assertRaises(SyncError) as caught:
                        self.engine().restore(ident)
                    self.assertListed(caught.exception.kept, reason)
                    self.assertListed(self.engine().restore(ident, keep_changes=True)['kept'], reason)
                self.assertPutBackLater(ident)

    def test_newer_edits_are_named_first(self):
        ident = self.fresh()
        self.serato('update space set revision=99')
        with barrier(self.root, ['chflags', 'uchg']), self.assertRaisesRegex(SyncError, 'would lose those newer edits'):
            self.engine().restore(ident)

    def test_a_missing_library_is_still_called_missing(self):
        ident = self.fresh()
        self.root.unlink()
        with barrier(self.root.parent, ['chmod', '555']), self.assertRaisesRegex(SyncError, "isn't there any more"):
            self.engine().restore(ident)


class SyncToOne(LibraryCase):
    def test_a_sync_is_refused_before_any_song_is_written(self):
        writes = []
        self.patch('libsync.engine.write_tags', lambda *args, **options: writes.append(args))
        for name, (what, command, reason) in self.BARRIERS.items():
            with self.subTest(barrier=name):
                engine = self.engine()
                ident = engine.preview(self.settings, None)['id']
                with barrier(self.path(what), command):
                    with self.assertRaises(SyncError) as caught:
                        engine.apply(ident, tags=True)
                self.assertExplained(str(caught.exception), reason, 'check the changes again')
                self.assertFalse(caught.exception.can_keep)
                self.assertEqual((writes, engine.history()), ([], []))
                self.assertPutBack()

    def test_a_review_of_one_that_cannot_be_read_says_what_to_do(self):
        for name in ('unreadable', 'closed folder'):
            what, command, reason = self.BARRIERS[name]
            with self.subTest(barrier=name), barrier(self.path(what), command):
                with self.assertRaises(SyncError) as caught:
                    self.engine().preview(self.settings, None)
                self.assertExplained(str(caught.exception), reason, 'check the changes again')

    def test_one_that_was_locked_before_the_review_is_refused_too(self):
        engine = self.engine()
        with barrier(self.root, ['chflags', 'uchg']):
            ident = engine.preview(self.settings, None)['id']
            with self.assertRaisesRegex(SyncError, 'Your Serato library is locked'):
                engine.apply(ident, tags=True)
        self.assertPutBack()

    def test_a_sync_that_only_sends_cues_goes_on(self):
        engine = self.engine()
        # The second sync tells Serato DJ the size the songs have since the first one.
        self.sync(engine)
        self.sync(engine)
        self.rekordbox("update djmdCue set InMsec=5000 where ContentID='2'")
        library = self.root.read_bytes()
        with barrier(self.root, ['chflags', 'uchg']):
            ident = self.sync(engine)['id']
            self.assertEqual(engine.restore(ident)['kept'], [])
        self.assertEqual(self.root.read_bytes(), library)

    def test_one_that_becomes_so_while_the_songs_are_written(self):
        real = module.write_tags
        for moment in ('songs', 'install'):
            for name, (what, command, reason) in self.BARRIERS.items():
                with self.subTest(moment=moment, barrier=name), contextlib.ExitStack() as stack:
                    engine = self.engine()
                    ident = engine.preview(self.settings, None)['id']
                    calls, install = [], Engine._install_database

                    def close():
                        if not calls:
                            calls.append(1)
                            stack.enter_context(barrier(self.path(what), command))

                    def write(*args, **options):
                        real(*args, **options)
                        if moment == 'songs':
                            close()

                    def put(*args):
                        close()
                        install(*args)

                    with mock.patch.object(module, 'write_tags', write), \
                            mock.patch.object(Engine, '_install_database', put):
                        with self.assertRaises(SyncError) as caught:
                            engine.apply(ident, tags=True)
                    self.assertRegex(str(caught.exception), f'{reason}.*In Finder')
                    if engine.pending_recovery():
                        engine.restore(ident, keep_changes=True)
                    self.assertEqual(engine.pending_recovery(), [])
                self.assertPutBack()

    def test_one_that_becomes_so_after_it_was_replaced(self):
        real = module.atomic_json
        for name, (what, command, reason) in self.BARRIERS.items():
            with self.subTest(barrier=name):
                ident = self.fresh()
                self.engine().restore(ident)
                engine, calls = self.engine(), []
                ident = engine.preview(self.settings, None)['id']
                with contextlib.ExitStack() as stack:
                    def save(path, value):
                        if Path(path).name == 'ownership.json' and not calls:
                            calls.append(1)
                            stack.enter_context(barrier(self.path(what), command))
                            raise OSError('full')
                        real(path, value)

                    with mock.patch.object(module, 'atomic_json', save), self.assertRaises(SyncError) as caught:
                        engine.apply(ident, tags=True)
                    self.assertTrue(caught.exception.can_keep)
                    self.assertListed(caught.exception.kept, reason)
                    self.assertEqual(str(caught.exception).lower().count('use undo'), 1)
                    self.assertListed(engine.restore(ident, keep_changes=True)['kept'], reason)
                    self.assertEqual(engine.pending_recovery(), [])
                self.assertPutBackLater(ident)


if __name__ == '__main__':
    unittest.main()
