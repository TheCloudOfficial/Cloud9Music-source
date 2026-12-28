"""Import explicitly selected Apple Music/iTunes XML snapshots, without library access."""
import base64
from datetime import datetime
import hashlib
import io
from pathlib import Path
import plistlib
import re
import xml.etree.ElementTree as ET

from .playlist_files import _local_path, _number, _require_downloaded, _warn_missing
from .model import Library, Playlist, Track
from .safety import SyncError, file_stamp

MAX_BYTES = 225 * 1024 * 1024
MAX_ELEMENTS = 9_000_000
MAX_DEPTH = 64
PLIST_DOCTYPE = re.compile(
    rb'<!DOCTYPE\s+plist\s+PUBLIC\s+"-//Apple//DTD PLIST 1\.0//EN"\s+'
    rb'"https?://www\.apple\.com/DTDs/PropertyList-1\.0\.dtd"\s*>', re.IGNORECASE)


class _UniqueKeys(dict):
    def __setitem__(self, key, value):
        if key in self:
            raise ValueError('duplicate XML dictionary key')
        super().__setitem__(key, value)


def _text(value):
    return value if isinstance(value, str) else ''


def _ident(value):
    if type(value) is int and value > 0:
        return str(value)
    if isinstance(value, str) and value and len(value) <= 128:
        return value
    raise SyncError('Apple Music XML records need stable track and playlist IDs.')


def _document(data):
    # Apple's standard external declaration is allowed; no DTD is fetched or expanded.
    plain = data.replace(b'\0', b'')
    declarations = PLIST_DOCTYPE.sub(b'', plain).upper()
    if b'<!DOCTYPE' in declarations or b'<!ENTITY' in declarations:
        raise SyncError('Custom XML document types and entities are not supported.')
    count, depth = 0, 0
    for event, _ in ET.iterparse(io.BytesIO(data), events=('start', 'end')):
        if event == 'start':
            count += 1
            depth += 1
            if count > MAX_ELEMENTS or depth > MAX_DEPTH:
                raise SyncError('Apple Music XML exceeds the element or nesting limit.')
        else:
            depth -= 1
    document = plistlib.loads(data, fmt=plistlib.FMT_XML, dict_type=_UniqueKeys)
    if (not isinstance(document, dict) or not isinstance(document.get('Tracks'), dict)
            or not isinstance(document.get('Playlists', []), list)):
        raise SyncError('Choose an Apple Music or iTunes library/playlist XML export.')
    return document


def read_music_xml(path: Path) -> Library:
    """Read a bounded XML export. Missing and online-only records remain references."""
    try:
        path = Path(path).expanduser().resolve(strict=True)
        if not path.is_file() or path.suffix.lower() != '.xml':
            raise SyncError('Choose a local Apple Music or iTunes .xml export.')
        _require_downloaded(path)
        before = file_stamp(path)
        with path.open('rb') as stream:
            data = stream.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise SyncError('Apple Music XML files are limited to 225 MiB.')
        document = _document(data)
        lib, track_ids = Library(), {}
        fields = {'Name': 'title', 'Artist': 'artist', 'Album': 'album', 'Genre': 'genre',
                  'Comments': 'comments', 'Composer': 'composer'}
        for key, entry in document['Tracks'].items():
            if not isinstance(entry, dict):
                raise SyncError('Apple Music XML has an invalid track record.')
            track_id = _ident(entry.get('Track ID', key))
            if track_id in track_ids:
                raise SyncError('Apple Music XML track IDs must be unique.')
            location = ''
            try:
                location = _local_path(_text(entry.get('Location')), path.parent)
            except (ValueError, OSError, RuntimeError) as error:
                lib.warn('playlist_remote', f'Unavailable Apple Music track {track_id}: {error}')
            persistent = _ident(entry.get('Persistent ID', track_id))
            # Bind the external ID to its actual reference, never to its tags or another recording.
            ident = hashlib.sha256((persistent + '\0' + location).encode()).hexdigest()
            if ident in lib.tracks:
                raise SyncError('Apple Music XML persistent track references must be unique.')
            track_ids[track_id] = ident
            track = Track(ident, location, **{field: _text(entry.get(attribute))
                                             for attribute, field in fields.items()})
            track.title = track.title or Path(location.replace('\\', '/')).stem or f'Missing track {track_id}'
            track.year = str(entry['Year']) if type(entry.get('Year')) is int else ''
            for key, field in (('Date Added', 'source_added'), ('Release Date', 'release_date'),
                               ('Play Date UTC', 'last_played')):
                date_value = entry.get(key)
                if isinstance(date_value, datetime):
                    # plist dates encode UTC; keep their calendar day on every laptop.
                    setattr(track, field, date_value.date().isoformat())
            track.bpm = _number(entry.get('BPM'), 1000)
            track.duration = _number(entry.get('Total Time'), 10_000_000_000) / 1000
            track.rating = _number(entry.get('Rating'), 100) / 100
            track.play_count = round(_number(entry.get('Play Count'), 1_000_000))
            lib.tracks[ident] = track
            _warn_missing(lib, track)
        playlist_ids = set()
        for order, entry in enumerate(document.get('Playlists', [])):
            if not isinstance(entry, dict) or not isinstance(entry.get('Playlist Items', []), list):
                raise SyncError('Apple Music XML has an invalid playlist record.')
            ident = _ident(entry.get('Playlist Persistent ID', entry.get('Playlist ID')))
            if ident in playlist_ids:
                raise SyncError('Apple Music XML playlist IDs must be unique.')
            playlist_ids.add(ident)
            smart = 'Smart Info' in entry or 'Smart Criteria' in entry
            if any(key in entry and not isinstance(entry[key], bytes) for key in ('Smart Info', 'Smart Criteria')):
                raise SyncError('Apple Music XML has invalid binary smart playlist rules.')
            parent = entry.get('Parent Persistent ID')
            playlist = Playlist(ident, _text(entry.get('Name')) or 'Untitled',
                                _ident(parent) if parent else 'root', order,
                                entry.get('Folder') is True, smart)
            if smart:
                playlist.native_rules = {'source': 'apple_music', 'format': 'plist',
                    **{key: base64.b64encode(entry[key]).decode() for key in ('Smart Info', 'Smart Criteria')
                       if isinstance(entry.get(key), bytes)}}
                lib.warn('smart_snapshot',
                         f'“{playlist.name}” imported as a membership snapshot; native smart rules are retained.')
            for item in entry.get('Playlist Items', []):
                if not isinstance(item, dict):
                    raise SyncError('Apple Music XML has an invalid playlist member.')
                track_id = _ident(item.get('Track ID'))
                if track_id not in track_ids:
                    missing = 'missing:' + track_id
                    track_ids[track_id] = missing
                    lib.tracks[missing] = Track(missing, '', title=f'Missing track {track_id}')
                    _warn_missing(lib, lib.tracks[missing])
                playlist.tracks.append(track_ids[track_id])
            lib.playlists.append(playlist)
        parents = {p.id: p.parent for p in lib.playlists}
        for playlist in lib.playlists:
            current, seen = playlist.id, set()
            while current in parents:
                if current in seen or len(seen) >= MAX_DEPTH:
                    raise SyncError('Apple Music XML playlist folders contain a cycle '
                                    'or exceed the nesting limit.')
                seen.add(current)
                current = parents[current]
            if playlist.parent not in parents and playlist.parent != 'root':
                lib.warn('playlist_parent',
                         f'“{playlist.name}” has an unavailable parent; imported at Collection root.')
                playlist.parent = 'root'
        if file_stamp(path) != before:
            raise SyncError('Apple Music XML changed while being read. Select the export again.')
        return lib
    except (OSError, ValueError, TypeError, OverflowError, RuntimeError, ET.ParseError,
            plistlib.InvalidFileException) as error:
        raise SyncError(f'Apple Music XML could not be read: {error}') from error
