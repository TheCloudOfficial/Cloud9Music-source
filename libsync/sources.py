"""Playlists that come from a file, or from a list of songs, instead of a DJ library."""
import hashlib
import math
import re
from pathlib import Path
from unicodedata import normalize

from .model import Library, Playlist, Track, selected_branches
from .playlist_files import read_any
from .safety import SyncError, fingerprint


def _scoped(key, ident):
    """An id that stays apart from other sources' ids, because every source shares one crate root in Serato DJ."""
    return hashlib.sha256(f'{key}\0{ident}'.encode('utf-8', 'surrogatepass')).hexdigest()[:12]


def _number(value):
    try:
        number = float(value or 0)
    except (TypeError, ValueError):
        return 0.0
    return number if math.isfinite(number) and number > 0 else 0.0


def _text(value):
    # Half of a surrogate pair is not text that a database or a file can store.
    return re.sub(r'[\ud800-\udfff]', '\ufffd', str(value or ''))


def _choose(library, selected, excluded):
    included, with_tracks = selected_branches(library.choices, selected, excluded)
    library.playlists = [playlist for playlist in library.playlists if playlist.id in included]
    for playlist in library.playlists:
        if playlist.id not in with_tracks:
            playlist.tracks = []
    members = {ident for playlist in library.playlists for ident in playlist.tracks}
    library.tracks = {ident: track for ident, track in library.tracks.items() if ident in members}
    library.warnings = [warning for warning in library.warnings
                        if warning.get('track') is None or warning['track'] in members]
    return library


class FileSource:
    """An M3U, M3U8, rekordbox XML or Apple Music XML file."""
    def __init__(self, path: Path):
        self.path: Path | None = Path(path).expanduser().resolve()
        self.key = 'file:' + normalize('NFC', str(self.path))
        self.label = self.path.name
        # An M3U line holds a label such as "Artist - Title", never the song's real details.
        self.has_details = self.path.suffix.lower() == '.xml'

    def library(self, selected: list[str] | None = None, excluded: tuple = ()) -> Library:
        before = fingerprint(self.path)
        library = read_any(self.path)
        if fingerprint(self.path) != before:
            raise SyncError(f'{self.label} changed while it was being read. Try again.')
        library.source_fingerprint = before
        for playlist in library.playlists:
            playlist.id = _scoped(self.key, playlist.id)
            if playlist.parent != 'root':
                playlist.parent = _scoped(self.key, playlist.parent)
        library.choices = [{'id': playlist.id, 'parent': playlist.parent, 'name': playlist.name,
                            'folder': playlist.folder} for playlist in library.playlists]
        # The writers list each missing song themselves.
        library.warnings = [warning for warning in library.warnings if warning['code'] != 'playlist_missing']
        return _choose(library, selected, excluded)


class ListSource:
    """One playlist made from songs Cloud9Music already knows, in playing order."""
    path: Path | None = None
    has_details = True

    def __init__(self, name: str, songs: list[dict]):
        self.label = _text(name) if name.strip() else 'Untitled'
        self.key = 'list:' + normalize('NFC', self.label)
        self.songs = songs

    def library(self, selected: list[str] | None = None, excluded: tuple = ()) -> Library:
        library = Library()
        playlist = Playlist(_scoped(self.key, ''), self.label)
        for number, song in enumerate(self.songs):
            path = _text(song.get('path'))
            ident = path or f'missing:{number}'
            if ident not in library.tracks:
                library.tracks[ident] = Track(
                    ident, path, bpm=_number(song.get('bpm')), duration=round(_number(song.get('duration'))),
                    **{field: _text(song.get(field)) for field in ('title', 'artist', 'genre', 'key')})
            playlist.tracks.append(ident)
        library.playlists.append(playlist)
        library.choices = [{'id': playlist.id, 'parent': 'root', 'name': playlist.name, 'folder': False}]
        return _choose(library, selected, excluded)
