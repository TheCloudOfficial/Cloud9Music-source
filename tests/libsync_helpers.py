"""Synthetic libraries and audio for the libsync tests."""
import shutil
import sqlite3
import subprocess
import unittest
import wave
from pathlib import Path

SCHEMA = Path(__file__).parent / 'fixtures' / 'serato202.sql'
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
