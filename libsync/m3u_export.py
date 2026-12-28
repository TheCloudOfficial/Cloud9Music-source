"""Write a Library's playlists as M3U8 files, with folders as directories."""
import math
import re
from collections import defaultdict
from itertools import count
from pathlib import Path
from unicodedata import category, normalize

from .model import Library
from .safety import SyncError, available, disk_full, plain_error

UNSAFE_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f\ud800-\udfff]')
LINE_BREAKS = re.compile(r'[\x00-\x1f\x7f\x85\u2028\u2029]+')
NAME_BYTES = 200


def file_name(name):
    assigned = ''.join('_' if category(char) == 'Cn' else char for char in name)
    safe = UNSAFE_NAME.sub('_', assigned).strip().lstrip('. ')
    return safe.encode('utf-8')[:NAME_BYTES].decode('utf-8', errors='ignore').rstrip() or 'Untitled'


def numbered(name):
    yield name
    for number in count(2):
        yield f'{name} ({number})'


def one_line(text):
    return LINE_BREAKS.sub(' ', str(text).encode('utf-8', errors='replace').decode('utf-8')).strip()


def compatible(text):
    return normalize('NFKC', text).casefold()


def entry(track):
    if track is None or not track.path:
        return None
    path = Path(track.path).expanduser()
    if not path.is_absolute() or LINE_BREAKS.search(str(path)) or not available(path):
        return None
    artist, title = one_line(track.artist), one_line(track.title) or one_line(path.stem)
    label = title if not artist or compatible(title).startswith(compatible(artist)) else f'{artist} - {title}'
    seconds = int(track.duration) if track.duration and math.isfinite(track.duration) else 0
    return f'#EXTINF:{seconds},{label}\n{path}\n'


def new_folder(parent, name, used):
    for candidate in numbered(name):
        path = parent / candidate
        spelling = normalize('NFC', candidate).casefold()
        if spelling in used or path.is_symlink() or (path.exists() and not path.is_dir()):
            continue
        used.add(spelling)
        path.mkdir(exist_ok=True)
        return path


def new_file(parent, name, text):
    for candidate in numbered(name):
        try:
            with open(parent / f'{candidate}.m3u8', 'x', encoding='utf-8', errors='surrogateescape') as handle:
                handle.write(text)
            return
        except FileExistsError:
            continue


def write_playlists(library: Library, folder: Path) -> dict:
    folder = Path(folder)
    by_id = {playlist.id: playlist for playlist in library.playlists}
    if len(by_id) != len(library.playlists):
        raise SyncError('Playlist IDs are duplicated')
    children = defaultdict(list)
    for playlist in library.playlists:
        seen, parent = {playlist.id}, playlist.parent
        while parent in by_id:
            if parent in seen:
                raise SyncError('Playlist hierarchy contains a cycle')
            seen.add(parent)
            parent = by_id[parent].parent
        children[playlist.parent if playlist.parent in by_id else None].append(playlist)
    report = {'folder': str(folder), 'playlists': 0, 'songs': 0, 'skipped': 0}

    def walk(parent_id, directory):
        folders = set()
        for playlist in sorted(children[parent_id], key=lambda p: (p.order, p.id)):
            name = file_name(playlist.name)
            is_folder = playlist.folder or bool(children[playlist.id])
            target = new_folder(directory, name, folders) if is_folder else directory
            if playlist.tracks or not is_folder:
                entries = [entry(library.tracks.get(ident)) for ident in playlist.tracks]
                written = [line for line in entries if line is not None]
                new_file(target, name, f'#EXTM3U\n#PLAYLIST:{one_line(playlist.name)}\n' + ''.join(written))
                report['playlists'] += 1
                report['songs'] += len(written)
                report['skipped'] += len(entries) - len(written)
            if is_folder:
                walk(playlist.id, target)

    try:
        folder.mkdir(parents=True, exist_ok=True)
        walk(None, folder)
    except OSError as error:
        if disk_full(error):
            raise plain_error(error, folder) from error
        raise SyncError(f"Cloud9Music couldn't save the playlist files in {folder} ({error.strerror or error}). "
                        'Choose another folder, then try again.') from error
    return report
