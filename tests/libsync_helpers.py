"""Synthetic libraries and audio for the libsync tests."""
import os
import shutil
import sqlite3
import struct
import subprocess
import tempfile
import unittest
import wave
from contextlib import closing, contextmanager
from pathlib import Path
from unittest import mock

SCHEMA = Path(__file__).parent / 'fixtures' / 'serato202.sql'
REKORDBOX_SCHEMA = '''
    create table djmdContent(ID text, FolderPath text, Title text, ArtistID text, BPM int, AnalysisDataPath text);
    create table djmdArtist(ID text, Name text);
    create table djmdPlaylist(ID text, ParentID text, Name text, Attribute int, Seq int);
    create table djmdSongPlaylist(PlaylistID text, ContentID text, TrackNo int);
    create table djmdCue(ContentID text, Kind int, InMsec int, OutMsec int, Comment text);
    create table djmdMyTag(ID text, Name text, ParentID text, Attribute int);
    create table djmdSongMyTag(ContentID text, MyTagID text);
'''
# Every way to forbid what a tag write does, as arguments for chmod or chflags: first for a song, then for its folder.
SONG_BARRIERS = (['chmod', '444'], ['chflags', 'uchg'], ['chflags', 'uappnd'],
                 *(['chmod', '+a', f'everyone deny {right}'] for right in ('read', 'write', 'delete', 'readextattr')))
FOLDER_BARRIERS = (['chmod', '555'], ['chflags', 'uchg'], ['chflags', 'uappnd'],
                   *(['chmod', '+a', f'everyone deny {right}'] for right in ('add_file', 'delete_child', 'list')))
AUDIO = {'.wav', '.mp3', '.flac', '.m4a', '.aif', '.aiff', '.mp4'}
needs_ffmpeg = unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg needed for synthetic audio')


def make_wav(path, frames=b'\x01\x02' * 4410):
    with wave.open(str(path), 'wb') as handle:
        handle.setparams((1, 2, 44100, 0, 'NONE', 'not compressed'))
        handle.writeframes(frames)
    return path


def make_audio(path, seconds=0.25):
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', f'sine=frequency=440:duration={seconds}',
                    str(path)], check=True)
    return path


def audio_hash(path):
    return subprocess.check_output(['ffmpeg', '-v', 'error', '-i', str(path), '-map', '0:a:0',
                                    '-f', 'hash', '-hash', 'sha256', '-'])


def make_serato_db(path):
    connection = sqlite3.connect(path)
    connection.executescript(SCHEMA.read_text())
    connection.execute('insert into serato(time_created,revision) values(0,1)')
    connection.execute("insert into space(id,name,revision) values(8,'Serato Library',1)")
    connection.execute("insert into container(id,revision,parent_id,name,type,list_order,space_id)"
                       " values(0,1,NULL,'root',0,0,NULL)")
    connection.execute("insert into container(id,revision,parent_id,name,type,list_order,space_id)"
                       " values(1,1,0,'Serato Library root',0,1,8)")
    connection.commit()
    connection.close()
    return path


def write_analysis(path, beats):
    """A rekordbox analysis file with one beat grid; beats are (seconds, beat in bar, BPM)."""
    payload = struct.pack('>III', 0, 0x80000, len(beats))
    payload += b''.join(struct.pack('>HHI', beat, round(bpm * 100), round(time * 1000)) for time, beat, bpm in beats)
    tag = b'PQTZ' + struct.pack('>II', 24, 12 + len(payload)) + payload
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(b'PMAI' + struct.pack('>IIIIII', 28, 28 + len(tag), 0, 0, 0, 0) + tag)


@contextmanager
def barrier(path, command):
    """Make a song or a folder unwritable for a while."""
    mode = path.stat().st_mode & 0o777
    subprocess.run([shutil.which(command[0]), *command[1:], path], check=True)
    try:
        yield
    finally:
        os.chflags(path, 0)
        subprocess.run(['/bin/chmod', '-N', path], check=True)
        path.chmod(mode)


def pcm(path):
    with wave.open(str(path), 'rb') as audio:
        return audio.getparams(), audio.readframes(audio.getnframes())


class SyncCase(unittest.TestCase):
    """A rekordbox library, a Serato DJ 4 library and three songs, all in one temporary folder."""
    CLOUD_CHECKS = ('engine', 'rekordbox_library', 'serato_library', 'serato_export', 'xml_export', 'safety')

    def setUp(self):
        from libsync.engine import Settings

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()
        # Writers on one Mac share a lock folder, so test files that run at the same time would block each other.
        self.patch('libsync.safety.tempfile.gettempdir', return_value=str(self.tmp))
        self.state = self.tmp / 'state'
        (self.tmp / 'Serato').mkdir()
        (self.tmp / 'rekordbox').mkdir()
        (self.tmp / 'music').mkdir()
        self.root = make_serato_db(self.tmp / 'Serato' / 'root.sqlite')
        self.songs = [make_wav(self.tmp / 'music' / f'{name}.wav', bytes([number + 1, 0]) * 4410)
                      for number, name in enumerate(('one', 'two', 'three'))]
        self.master = self.tmp / 'rekordbox' / 'master.db'
        self.sql(self.master, REKORDBOX_SCHEMA)
        for number, song in enumerate(self.songs, 1):
            self.rekordbox('insert into djmdContent values(?,?,?,null,12800,null)', str(number), str(song), song.stem)
        self.add_playlist('p', 'Set', ['1', '2'])
        self.settings = Settings(str(self.master), str(self.root))
        self.before = self.root.read_bytes()

    def sql(self, path, script):
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript(script)

    def rekordbox(self, sql, *args):
        with closing(sqlite3.connect(self.master)) as db, db:
            db.execute(sql, args)

    def serato(self, sql, *args):
        with closing(sqlite3.connect(self.root)) as db, db:
            return db.execute(sql, args).fetchall()

    def add_playlist(self, ident, name, songs=(), parent='root', folder=False):
        self.rekordbox('insert into djmdPlaylist values(?,?,?,?,1)', ident, parent, name, int(folder))
        for number, song in enumerate(songs, 1):
            self.rekordbox('insert into djmdSongPlaylist values(?,?,?)', ident, song, number)

    def add_cue(self, song='1', start=100, label='Drop'):
        self.rekordbox('insert into djmdCue values(?,1,?,-1,?)', song, start, label)

    def add_song(self, ident, folder):
        """One more song, in a folder of its own and in no playlist."""
        (self.tmp / folder).mkdir()
        song = make_wav(self.tmp / folder / f'{folder}.wav', b'\x09\x00' * 4410)
        self.rekordbox('insert into djmdContent values(?,?,?,null,12800,null)', ident, str(song), song.stem)
        return song

    def add_grid(self, song, beats):
        write_analysis(self.master.parent / 'share' / f'{song}.DAT', beats)
        self.rekordbox('update djmdContent set AnalysisDataPath=? where ID=?', f'/{song}.DAT', song)

    def engine(self, process_check=lambda: None):
        from libsync.engine import Engine

        return Engine(self.state, '1.2.3', process_check=process_check)

    def sync(self, engine, selected=None, tags=True, **options):
        report = engine.preview(self.settings, selected, **options)
        self.assertEqual(engine.apply(report['id'], tags=tags)['status'], 'complete')
        return report

    def patch(self, target, *args, **kwargs):
        patcher = mock.patch(target, *args, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def put_in_cloud(self, *paths):
        """Mark songs as cloud-only, and fail the test if anything opens one."""
        inodes, names = {path.stat().st_ino for path in paths}, {str(path) for path in paths}
        for module in self.CLOUD_CHECKS:
            self.patch(f'libsync.{module}.cloud_only', lambda info: info.st_ino in inodes)
        real = open

        def guarded(file, *args, **kwargs):
            if str(file) in names:
                raise AssertionError(f'opened a cloud-only file: {file}')
            return real(file, *args, **kwargs)

        self.patch('builtins.open', guarded)
        self.patch('io.open', guarded)

    def crate(self, name):
        rows = self.serato('''select a.portable_id from container c join container_asset ca on ca.container_id=c.id
            join space_asset sa on sa.id=ca.space_asset_id join asset a on a.id=sa.asset_id
            where c.name=? order by ca.list_order, ca.id''', name)
        return ['/' + path for path, in rows]

    def crate_names(self):
        return [name for name, in self.serato('select name from container where type=1 order by id')]

    def audio_files(self):
        return sorted(path for path in self.tmp.rglob('*') if path.suffix.lower() in AUDIO)
