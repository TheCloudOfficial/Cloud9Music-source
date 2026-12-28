"""libsync.engine: undoing a sync when a song becomes unwritable while the engine works.

Run: .venv/bin/python -m unittest tests.test_libsync_unwritable_during
"""
import contextlib
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from libsync import engine as module  # noqa: E402
from libsync.engine import Engine  # noqa: E402
from libsync.safety import SyncError  # noqa: E402
from tests.libsync_helpers import barrier  # noqa: E402
from tests import test_libsync_unwritable as unwritable  # noqa: E402


@unittest.skipUnless(sys.platform == 'darwin', 'locks and access lists are set with the macOS tools')
class During(unwritable.UnwritableCase):
    def during(self, path, command, wanted, stack):
        """Put the barrier up at one moment of an Undo: before a song's own check, or once its copy exists."""
        real_song, real_check, calls = Engine._restore_song, module.require_same_songs, []

        def close():
            if not calls:
                calls.append(1)
                stack.enter_context(barrier(path, command))

        def restore_song(engine, *args):
            if wanted == 'before':
                close()
            return real_song(engine, *args)

        def process_check():
            if wanted == 'copied' and any(self.tmp.glob('*/.~c9-*')):
                copy = next(self.tmp.glob('*/.~c9-*'))
                if copy.parent in (path, path.parent):
                    close()

        def check(songs):
            if wanted == 'after':
                close()
            real_check(songs)

        stack.enter_context(mock.patch.object(Engine, '_restore_song', restore_song))
        stack.enter_context(mock.patch.object(module, 'require_same_songs', check))
        stack.enter_context(mock.patch.object(module, 'APPS_CHECK_SECONDS', 0))
        return self.engine(process_check)

    def test_one_that_becomes_so_during_the_undo_can_be_left(self):
        for moment in ('before', 'copied'):
            for case in self.cases(moment=moment):
                with case as (ident, index, path, command, reason):
                    with contextlib.ExitStack() as stack:
                        result = self.during(path, command, moment, stack).restore(ident, keep_changes=True)
                        self.assertListed(result['kept'], index, reason)
                        self.assertEqual(self.engine().pending_recovery(), [])
                        self.assertEqual(self.root.read_bytes(), self.before)
                    self.assertEqual(self.engine().restore(ident)['kept'], [])
                    self.assertPutBack()

    def test_one_that_becomes_so_during_the_undo_is_offered(self):
        for moment in ('before', 'copied'):
            for case in self.cases(moment=moment):
                with case as (ident, index, path, command, reason):
                    with contextlib.ExitStack() as stack:
                        engine = self.during(path, command, moment, stack)
                        with self.assertRaises(SyncError) as caught:
                            engine.restore(ident)
                        self.assertTrue(caught.exception.can_keep)
                        self.assertListed(caught.exception.kept, index, reason)
                        self.assertListed(self.engine().restore(ident, keep_changes=True)['kept'], index, reason)
                        self.assertEqual(self.engine().pending_recovery(), [])
                    self.assertEqual(self.engine().restore(ident)['kept'], [])
                    self.assertPutBack()

    def test_one_already_put_back_no_longer_matters(self):
        for case in self.cases():
            with case as (ident, index, path, command, reason):
                with contextlib.ExitStack() as stack:
                    self.assertEqual(self.during(path, command, 'after', stack).restore(ident)['kept'], [])
                self.assertPutBack()

    def test_one_that_becomes_so_during_a_sync_never_blocks_the_next_one(self):
        for name, (what, command, reason) in self.BARRIERS.items():
            for index in (0, 1):
                with self.subTest(barrier=name, index=index):
                    self.fresh()
                    self.engine().restore(self.engine().history()[0]['id'])
                    ident = self.engine().preview(self.settings, None)['id']
                    song = self.songs[index]
                    real, stack = Engine._install_database, contextlib.ExitStack()

                    def install(engine, source, *args):
                        if Path(source).name == 'before.sqlite':
                            return real(engine, source, *args)
                        stack.enter_context(barrier(song if what == 'song' else song.parent, command))
                        raise OSError('failed')

                    with stack:
                        with mock.patch.object(Engine, '_install_database', install):
                            with self.assertRaises(SyncError) as caught:
                                self.engine().apply(ident, tags=True)
                        self.assertTrue(caught.exception.can_keep)
                        self.assertListed(caught.exception.kept, index, reason)
                        engine = self.engine()
                        self.assertEqual(len(engine.pending_recovery()), 1)
                        self.assertListed(engine.restore(ident, keep_changes=True)['kept'], index, reason)
                        self.assertEqual(engine.pending_recovery(), [])
                    engine.restore(ident)
                    self.assertPutBack()


if __name__ == '__main__':
    unittest.main()
