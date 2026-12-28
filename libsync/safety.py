from contextlib import contextmanager
import fcntl
import hashlib
from itertools import chain
import json
import os
from pathlib import Path
import shutil
import tempfile
import subprocess
import threading


class SyncError(Exception):
    pass


class OperationCancelled(SyncError):
    pass


def file_stamp(path):
    p = Path(path)
    try:
        s = p.stat()
        return stat_stamp(s)
    except FileNotFoundError:
        return None


def stat_stamp(info):
    return {'size': info.st_size, 'mtime': info.st_mtime_ns, 'ctime': info.st_ctime_ns,
            'inode': info.st_ino, 'device': info.st_dev}


def fingerprint(path):
    return {suffix: file_stamp(str(path) + suffix) for suffix in ('', '-wal', '-shm', '-journal')}


def require_no_journals(path):
    if any(Path(str(path) + suffix).exists() for suffix in ('-wal', '-shm', '-journal')):
        raise SyncError('Live database sidecar (WAL or journal) exists. Open and quit Serato, then scan again.')


def fsync_file(path):
    with open(path, 'rb') as handle:
        os.fsync(handle.fileno())


def snapshot(source, destination):
    source, destination = Path(source).resolve(), Path(destination).resolve()
    if source == destination:
        raise SyncError('Snapshot destination must differ from its source.')
    if not source.is_file():
        raise SyncError(f'Library does not exist: {source}')
    before = fingerprint(source)
    for suffix, stamp in before.items():
        original = Path(str(source) + suffix)
        if stamp and cloud_only(original.stat()):
            raise SyncError(f'{original.name} is in the cloud, not on this Mac. '
                            'Make it available offline, then try again.')
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    for suffix, stamp in before.items():
        target = Path(str(destination) + suffix)
        if stamp:
            shutil.copyfile(str(source) + suffix, target)
            target.chmod(0o600)
        elif target.exists():
            target.unlink()
    if before != fingerprint(source):
        raise SyncError('Library changed while being read. Close the DJ apps and retry.')
    return before


def digest(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def durable_mkdir(path):
    path=Path(path)
    missing = []
    parent = path
    while not parent.exists():
        missing.append(parent)
        parent = parent.parent
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    for directory in reversed(missing):
        fsync_dir(directory.parent)


def atomic_json(path, data):
    path = Path(path)
    durable_mkdir(path.parent)
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush(); os.fsync(f.fileno())
        durable_replace(tmp, path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)


def fsync_dir(path):
    fd = os.open(path, os.O_RDONLY)
    try: os.fsync(fd)
    finally: os.close(fd)


def durable_replace(source, destination):
    os.replace(source, destination)
    fsync_dir(Path(destination).parent)


def available(path):
    try: return Path(path).is_file()
    except OSError: return False


def cloud_only(info: os.stat_result) -> bool:
    return bool(getattr(info, 'st_flags', 0) & 0x40000000)


def running_dj_apps():
    names = {'rekordbox', 'rekordboxagent', 'serato dj pro', 'serato dj lite', 'lexicon', 'serato studio'}
    # ps, not psutil: psutil.name() may read cmdline, which on macOS can raise SystemError for an
    # unrelated process. An incomplete process scan is never swallowed.
    try:
        result = subprocess.run(['/bin/ps', '-axo', 'comm='], capture_output=True,
                                text=True, errors='replace', check=True, timeout=10)
        if not result.stdout.strip():raise ValueError('Empty process list')
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        raise SyncError('Could not check running apps. No further writes were attempted; '
                        'retry after closing DJ apps.') from e
    return sorted({Path(line.strip()).name for line in result.stdout.splitlines()
                   if Path(line.strip()).name.lower() in names})


def require_apps_closed():
    apps = running_dj_apps()
    if apps: raise SyncError('Quit these apps before applying: ' + ', '.join(apps))


class OperationLock:
    """A local thread lock plus a process lock shared by all app instances."""
    def __init__(self, path):
        self.path=Path(path);self.thread=threading.Lock();self.handle=None

    def acquire(self, blocking=False):
        if not self.thread.acquire(blocking):return False
        try:
            self.path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
            self.handle=open(self.path,'a+b')
            fcntl.flock(self.handle,fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
            return True
        except BlockingIOError:
            self.handle.close();self.handle=None;self.thread.release();return False
        except Exception:
            if self.handle:self.handle.close()
            self.handle=None;self.thread.release();raise

    def release(self):
        try:
            fcntl.flock(self.handle, fcntl.LOCK_UN)
        finally:
            self.handle.close()
            self.handle = None
            self.thread.release()


def _lock_directory():
    # Library Sync uses this folder too, so the two apps never write the same library at once.
    return Path(tempfile.gettempdir()) / f'rb-to-serato-locks-{os.getuid()}'


def destination_lock(path):
    key = hashlib.sha256(str(Path(path).resolve()).encode()).hexdigest()
    return OperationLock(_lock_directory() / key)


@contextmanager
def locked_media_file(path):
    # Older writers reserve individual paths. Use their lock through each file change.
    lock = destination_lock(path)
    if not lock.acquire(False):
        raise SyncError('Another operation is using this music file.')
    try:
        yield
    finally:
        lock.release()


def acquire_media_batch(paths):
    """Hold one cross-process lock through commit or rollback, regardless of track count."""
    paths = iter(paths)
    first = next(paths, None)
    if first is None:
        return None
    batch = OperationLock(_lock_directory() / 'media-writer.lock')
    if not batch.acquire(False):
        raise SyncError('Another operation is updating music files. Retry after it finishes.')
    try:
        # Detect an existing legacy writer before starting to change this batch.
        for path in chain((first,), paths):
            with locked_media_file(path):
                pass
    except BaseException:
        batch.release()
        raise
    return batch
