"""Read local M3U and XML playlist files without modifying their media."""
import base64
import hashlib
import io
import json
import math
import ntpath
from pathlib import Path
import re
import struct
from urllib.parse import unquote, urlsplit
import xml.etree.ElementTree as ET

from .model import REKORDBOX_COLORS, Cue, Library, Playlist, Track, canonical_date
from .safety import SyncError, cloud_only, plain_error


_MAX_BYTES = 32 * 1024 * 1024
_MAX_ENTRIES = 100_000
_MAX_XML_BYTES = 200 * 1024 * 1024
_MAX_XML_ELEMENTS = 2_000_000
_MAX_DEPTH = 64
_UNREADABLE = ("That isn't a playlist file Cloud9Music can read. "
               'Choose an M3U, a rekordbox XML or an Apple Music XML.')


def _require_downloaded(path):
    if cloud_only(path.stat()):
        raise SyncError(f'{path.name} is in the cloud, not on this Mac. Make it available offline, then try again.')


def _local_path(value, parent):
    if not value or '\0' in value:
        raise ValueError('missing or invalid local path')
    if re.match(r'^[A-Za-z]:[\\/]', value):
        return ntpath.normpath(value)
    if value.startswith(('\\\\', '//')):
        raise ValueError('remote paths are not imported')
    parsed = urlsplit(value)
    if parsed.scheme:
        if parsed.scheme.lower() != 'file' or parsed.netloc.lower() not in ('', 'localhost'):
            raise ValueError('remote URLs are not imported')
        if parsed.query or parsed.fragment:
            raise ValueError('invalid local file URL')
        value = unquote(parsed.path, errors='strict')
        if '\0' in value:
            raise ValueError('invalid local file URL')
        if re.match(r'^/[A-Za-z]:/', value):
            return ntpath.normpath(value[1:])
        if not value.startswith('/') or value.startswith('//') or '\0' in value:
            raise ValueError('invalid local file URL')
    else:
        value = value.replace('\\', '/')
        if value.startswith('//'):
            raise ValueError('remote paths are not imported')
    path = Path(value).expanduser()
    return str((path if path.is_absolute() else parent / path).resolve())


def _positive_int_text(value):
    return '' if value is None or value.strip() in ('', '0') else value.strip()


def _colour_rgb(value):
    digits = (value or '').strip()
    digits = digits[2:] if digits[:2].lower() == '0x' else digits
    valid = re.fullmatch(r'[0-9a-fA-F]{6}', digits) and digits.upper() not in ('FFFFFF', '000000')
    return digits.upper() if valid else ''


def _number(value, maximum):
    try:
        result = float(value)
        return result if math.isfinite(result) and 0 <= result <= maximum else 0
    except (TypeError, ValueError):
        return 0


def _warn_missing(lib, track):
    # A Windows path imported on another OS remains a missing reference.
    try:
        present = bool(track.path) and Path(track.path).is_file()
    except OSError:
        present = False
    if not present:
        lib.warn('playlist_missing', f'Missing audio retained: {track.path or track.title}', track.id)


def m3u_entries(path, data):
    """Read bounded occurrences, keeping repeats and unsupported paths."""
    warnings = []
    if len(data) > _MAX_BYTES:
        raise SyncError('Playlist files are limited to 32 MiB.')
    try:
        text = data.decode('utf-8-sig')
    except UnicodeDecodeError:
        if path.suffix.lower() == '.m3u8':
            raise SyncError('M3U8 playlists must use UTF-8 encoding.')
        text = data.decode('cp1252', errors='replace')
        warnings.append('Read legacy M3U text as Windows-1252; check imported names.')
    name, entries = path.stem, []
    title, duration = '', 0
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith('#EXTINF:'):
            length, _, title = line[8:].partition(',')
            duration = round(_number(length, 10_000_000))
            continue
        if line.startswith('#PLAYLIST:'):
            name = line[10:].strip() or path.stem
            continue
        if line.startswith('#'):
            continue
        if len(entries) >= _MAX_ENTRIES:
            raise SyncError('Playlist exceeds the 100,000 entry limit.')
        try:
            location = _local_path(line, path.parent)
            reason = ''
        except (ValueError, OSError, RuntimeError) as error:
            location, reason = None, str(error)
        entries.append({'title': title or Path((location or line).replace('\\', '/')).stem,
                        'path': location, 'source': line, 'reason': reason, 'duration': duration})
        title, duration = '', 0
    return name, entries, warnings


def _m3u(path, data):
    lib = Library()
    name, entries, warnings = m3u_entries(path, data)
    for warning in warnings:
        lib.warn('playlist_encoding', warning)
    playlist = Playlist('m3u', name)
    lib.playlists.append(playlist)
    for entry in entries:
        location = entry['path']
        if location is None:
            lib.warn('playlist_remote', f"Skipped playlist path {entry['source']}: {entry['reason']}")
            continue
        ident = hashlib.sha256(location.encode('utf-8')).hexdigest()
        if ident not in lib.tracks:
            track = Track(ident, location, title=entry['title'], duration=entry['duration'])
            lib.tracks[ident] = track
            _warn_missing(lib, track)
        playlist.tracks.append(ident)
    return lib


def _markers(entry, track, lib):
    used_slots = set()
    for marker in entry.findall('POSITION_MARK'):
        try:
            kind = marker.get('Type')
            if kind not in ('0', '4'):
                raise ValueError('unsupported marker type')
            start = float(marker.get('Start', ''))
            end = float(marker.get('End', '')) if kind == '4' else -1
            if (not math.isfinite(start) or not 0 <= start <= 0xffffffff / 1000
                    or not math.isfinite(end) or (kind == '4' and
                    not start < end <= 0xffffffff / 1000)):
                raise ValueError('invalid cue or loop time')
            try:
                slot = int(marker.get('Num', '-1'))
                if slot not in range(-1, 16) or slot in used_slots:
                    raise ValueError
            except ValueError:
                lib.warn('playlist_marker', 'Invalid or duplicate hot cue slot retained as a memory cue.', track.id)
                slot = -1
            if slot >= 0:
                used_slots.add(slot)
            try:
                color = tuple(int(marker.get(channel, '255')) for channel in ('Red', 'Green', 'Blue'))
                if any(component not in range(256) for component in color):
                    raise ValueError
            except ValueError:
                color = (255, 255, 255)
                lib.warn('playlist_marker', 'Invalid marker color replaced with white.', track.id)
            track.cues.append(Cue(round(start * 1000), round(end * 1000) if kind == '4' else -1,
                                  slot if slot >= 0 else None, marker.get('Name', ''), color))
        except (TypeError, ValueError, OverflowError) as error:
            lib.warn('playlist_marker', f'Unsupported marker skipped: {error}', track.id)

    tempos = entry.findall('TEMPO')
    if not tempos:
        return
    try:
        if len(tempos) > _MAX_ENTRIES:
            raise ValueError('tempo grid exceeds the 100,000 anchor limit')
        segments = []
        for tempo in tempos:
            start, bpm = float(tempo.get('Inizio', '')), float(tempo.get('Bpm', ''))
            beat = int(tempo.get('Battito', ''))
            if (tempo.get('Metro', '4/4') != '4/4' or beat not in range(1, 5)
                    or not math.isfinite(start) or not 0 <= start <= 0xffffffff / 1000
                    or not math.isfinite(bpm) or not 0 < bpm <= 1000):
                raise ValueError('invalid or unsupported tempo segment')
            if segments and start <= segments[-1][0]:
                raise ValueError('tempo segments must increase in time')
            segments.append((start, beat, bpm))
        beats = []
        for index, (start, beat, bpm) in enumerate(segments):
            if index + 1 == len(segments):
                beats.append((start, beat, bpm))
                continue
            finish, next_beat, _ = segments[index + 1]
            count = round((finish - start) * bpm / 60)
            if (count <= 0 or abs(finish - start - count * 60 / bpm) > .002
                    or (beat - 1 + count) % 4 + 1 != next_beat):
                raise ValueError('tempo segment timing or bar position is inconsistent')
            if len(beats) + count >= _MAX_ENTRIES:
                raise ValueError('tempo grid exceeds the 100,000 beat limit')
            beats.extend((start + offset * 60 / bpm, (beat - 1 + offset) % 4 + 1, bpm)
                         for offset in range(count))
        if not any(beat == 1 for _, beat, _ in beats):
            # A pickup-only XML anchor still defines the following downbeat exactly.
            start, beat, bpm = beats[-1]
            beats.extend((start + offset * 60 / bpm, (beat - 1 + offset) % 4 + 1, bpm)
                         for offset in range(1, 6 - beat))
        from .tags import beatgrid
        encoded = beatgrid(beats)
        track.beats = beats
        track.grid = base64.b64encode(encoded).decode('ascii')
    except (TypeError, ValueError, OverflowError, struct.error, SyncError) as error:
        track.grid_state = 'unsupported'
        lib.warn('playlist_grid', f'Unsupported tempo grid skipped: {error}', track.id)


def _xml(path, data):
    # Reject declarations before parsing, including UTF-16/32 representations.
    declarations = data.replace(b'\0', b'').upper()
    if b'<!DOCTYPE' in declarations or b'<!ENTITY' in declarations:
        raise SyncError('XML document types and entity declarations are not supported.')
    parser = ET.iterparse(io.BytesIO(data), events=('start', 'end'))
    count, depth = 0, 0
    for event, _ in parser:
        if event == 'start':
            count += 1
            depth += 1
            if count > _MAX_XML_ELEMENTS or depth > _MAX_DEPTH:
                raise SyncError('Playlist XML exceeds the element or nesting limit.')
        else:
            depth -= 1
    root = parser.root
    if (root.tag != 'DJ_PLAYLISTS' or len(root.findall('COLLECTION')) != 1
            or len(root.findall('PLAYLISTS')) != 1):
        raise SyncError('Choose a rekordbox DJ_PLAYLISTS XML export.')
    collection = root.find('COLLECTION')
    _xml_children(collection, 'TRACK', 'Entries')
    lib, locations = Library(), {}
    fields = {'Name': 'title', 'Artist': 'artist', 'Album': 'album', 'Genre': 'genre',
              'Tonality': 'key', 'Comments': 'comments', 'Label': 'label',
              'Composer': 'composer', 'Remixer': 'remixer', 'Year': 'year'}
    for entry in root.find('COLLECTION').findall('TRACK'):
        ident = entry.get('TrackID')
        if not ident or ident in lib.tracks:
            raise SyncError('XML track IDs must be present and unique.')
        location = ''
        try:
            location = _local_path(entry.get('Location', ''), path.parent)
            locations[location] = ident
        except (ValueError, OSError, RuntimeError) as error:
            lib.warn('playlist_remote', f'Unavailable XML track {ident}: {error}', ident)
        track = Track(ident, location, **{field: entry.get(attribute, '')
                                         for attribute, field in fields.items()})
        track.source_added = canonical_date(entry.get('DateAdded')) or ''
        track.grouping = entry.get('Grouping', '')
        track.track_number = _positive_int_text(entry.get('TrackNumber'))
        track.disc_number = _positive_int_text(entry.get('DiscNumber'))
        track.color_rgb = _colour_rgb(entry.get('Colour'))
        track.color = next((label for label, rgb in REKORDBOX_COLORS.items() if rgb == track.color_rgb), '')
        track.last_played = canonical_date(entry.get('LastPlayed')) or ''
        track.title = track.title or Path(location.replace('\\', '/')).stem or f'Missing track {ident}'
        track.bpm = _number(entry.get('AverageBpm'), 1000)
        track.duration = round(_number(entry.get('TotalTime'), 10_000_000))
        track.rating = _number(entry.get('Rating'), 255) / 255
        track.play_count = round(_number(entry.get('PlayCount'), 1_000_000))
        _markers(entry, track, lib)
        lib.tracks[ident] = track
        _warn_missing(lib, track)

    def nodes(container, parent='root', ancestry=()):
        _xml_children(container, 'NODE', 'Count')
        occurrences = {}
        for order, element in enumerate(container.findall('NODE')):
            name = element.get('Name', '').strip() or 'Untitled'
            occurrence = occurrences.get(name, 0)
            occurrences[name] = occurrence + 1
            branch = (*ancestry, (name, occurrence))
            ident = hashlib.sha256(json.dumps(branch, ensure_ascii=False).encode('utf-8')).hexdigest()
            kind = element.get('Type')
            if kind not in ('0', '1'):
                raise SyncError('Unsupported XML playlist node type.')
            playlist = Playlist(ident, name, parent, order, folder=kind == '0')
            lib.playlists.append(playlist)
            if playlist.folder:
                nodes(element, ident, branch)
                continue
            _xml_children(element, 'TRACK', 'Entries')
            key_type = element.get('KeyType', '0')
            if key_type not in ('0', '1'):
                raise SyncError('Unsupported XML playlist key type.')
            for member in element.findall('TRACK'):
                key = member.get('Key', '')
                if not key:
                    raise SyncError('XML playlist entry has no track key.')
                track_id = key
                if key_type == '1':
                    try:
                        location = _local_path(key, path.parent)
                    except (ValueError, OSError, RuntimeError):
                        location = ''
                    track_id = locations.get(location)
                    if track_id is None:
                        track_id = 'location:' + hashlib.sha256(key.encode('utf-8')).hexdigest()
                        if track_id not in lib.tracks:
                            lib.tracks[track_id] = Track(track_id, location,
                                                        title=Path(location).stem or 'Missing track')
                            _warn_missing(lib, lib.tracks[track_id])
                elif track_id not in lib.tracks:
                    lib.tracks[track_id] = Track(track_id, '', title=f'Missing track {key}')
                    _warn_missing(lib, lib.tracks[track_id])
                playlist.tracks.append(track_id)

    playlists = root.find('PLAYLISTS')
    top = playlists.findall('NODE')
    if len(top) == 1 and top[0].get('Type') == '0' and top[0].get('Name', '').upper() == 'ROOT':
        _xml_children(playlists, 'NODE', 'Count')
        playlists = top[0]
    nodes(playlists)
    return lib


def _xml_children(element, tag, count_attribute):
    if any(child.tag != tag for child in element):
        raise SyncError(f'Unsupported XML structure inside {element.tag}; expected {tag} entries.')
    count = element.get(count_attribute)
    if count is not None and (not re.fullmatch(r'[0-9]+', count) or int(count) != len(element)):
        raise SyncError(f'XML {element.tag} {count_attribute} count does not match its entries.')


def read_playlist_file(path: Path) -> Library:
    """Read a bounded local M3U/M3U8 or rekordbox XML file."""
    try:
        path = Path(path).expanduser().resolve(strict=True)
        if not path.is_file() or path.suffix.lower() not in {'.m3u', '.m3u8', '.xml'}:
            raise SyncError('Choose a local .m3u, .m3u8, or rekordbox .xml playlist file.')
        _require_downloaded(path)
        xml = path.suffix.lower() == '.xml'
        limit = _MAX_XML_BYTES if xml else _MAX_BYTES
        with path.open('rb') as handle:
            data = handle.read(limit + 1)
        if len(data) > limit:
            raise SyncError('Playlist XML files are limited to 200 MiB.' if xml
                            else 'Playlist files are limited to 32 MiB.')
        return _xml(path, data) if xml else _m3u(path, data)
    except (OSError, ValueError, RuntimeError, ET.ParseError) as error:
        plain = plain_error(error, path)
        raise (SyncError(f'Playlist could not be read: {error}') if plain is error else plain) from error


def _root_tag(path, limit):
    if not path.is_file():
        raise SyncError(_UNREADABLE)
    _require_downloaded(path)
    with path.open('rb') as handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise SyncError(f'XML playlist files are limited to {limit >> 20} MiB.')
    if b'<!ENTITY' in data.replace(b'\0', b'').upper():
        raise SyncError('XML document types and entity declarations are not supported.')
    for _, element in ET.iterparse(io.BytesIO(data), events=('start',)):
        return element.tag


def read_any(path: Path) -> Library:
    """Read any supported playlist file, telling the two XML formats apart by their root element."""
    from . import music_xml

    path = Path(path)
    suffix = path.suffix.lower()
    if suffix in ('.m3u', '.m3u8'):
        return read_playlist_file(path)
    if suffix != '.xml':
        raise SyncError(_UNREADABLE)
    try:
        tag = _root_tag(path.expanduser().resolve(strict=True), max(_MAX_XML_BYTES, music_xml.MAX_BYTES))
    except OSError as error:
        raise SyncError(f"{path.name} couldn't be opened. Check that it exists and that Cloud9Music may read it, "
                        'then try again.') from error
    except (ValueError, RuntimeError, ET.ParseError) as error:
        raise SyncError(_UNREADABLE) from error
    if tag == 'DJ_PLAYLISTS':
        return read_playlist_file(path)
    if tag == 'plist':
        return music_xml.read_music_xml(path)
    raise SyncError(_UNREADABLE)
