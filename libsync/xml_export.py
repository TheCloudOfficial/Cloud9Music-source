"""Serialize a Library as a standalone rekordbox XML file."""
import base64
import math
import struct
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

from .model import Library, canonical_date, effective_color_rgb, grid_problem
from .safety import SyncError, cloud_only, file_stamp
from .serato_export import CLOUD_MESSAGE, append_grid, clean, field_attributes
from .tags import SUPPORTED, beatgrid


def make_library_export(library: Library, folder_date: str, check_cancel, *, app_version: str = ''):
    check_cancel()
    title = f'Cloud9Music · {folder_date}'
    xml = ET.Element('DJ_PLAYLISTS', Version='1.0.0')
    ET.SubElement(xml, 'PRODUCT', Name='Cloud9Music', Version=app_version, Company='')
    collection = ET.SubElement(xml, 'COLLECTION')
    top = ET.SubElement(ET.SubElement(xml, 'PLAYLISTS'), 'NODE', Type='0', Name='ROOT', Count='1')
    destination = ET.SubElement(top, 'NODE', Type='0', Name=clean(title))
    warnings, media, crates = list(library.warnings), {}, []
    identifiers, paths, omitted = {}, {}, set()

    def warn(code, message, ident):
        warnings.append({'code': code, 'message': message, 'track': ident})

    def include(ident):
        check_cancel()
        if ident in identifiers:
            return identifiers[ident]
        identifiers[ident] = None
        track = library.tracks.get(ident)
        path = Path(track.path).expanduser() if track and track.path else None
        in_cloud = False
        try:
            info = path.stat() if path is not None and path.is_absolute() else None
            in_cloud = bool(info and path.is_file() and cloud_only(info))
            stamp = file_stamp(path) if info and path.is_file() and info.st_size and not in_cloud else None
        except OSError:
            stamp = None
        if not stamp or path.suffix.lower() not in SUPPORTED:
            omitted.add(ident)
            if in_cloud:
                warn('cloud_placeholder', CLOUD_MESSAGE.format(path=path), ident)
            else:
                warn('collection_skipped',
                     f'Unavailable or unsupported music file: {track.path if track else ident}', ident)
            return None
        canonical = str(path.resolve())
        if canonical in paths:
            identifiers[ident] = paths[canonical]
            return identifiers[ident]
        xml_id = str(len(paths) + 1)
        identifiers[ident] = paths[canonical] = xml_id
        media[str(path)] = stamp
        fields = {'Name': 'title', 'Artist': 'artist', 'Album': 'album', 'Genre': 'genre', 'Composer': 'composer',
                  'Comments': 'comments', 'Tonality': 'key', 'Label': 'label', 'Remixer': 'remixer'}
        attrs = {key: clean(getattr(track, field)) for key, field in fields.items()}
        for key, value in (('AverageBpm', track.bpm), ('TotalTime', track.duration), ('PlayCount', track.play_count)):
            if isinstance(value, (int, float)) and math.isfinite(value) and value >= 0:
                attrs[key] = str(value)
        if str(track.year).isdigit():
            attrs['Year'] = str(track.year)
        attrs.update(field_attributes(effective_color_rgb(track), track.track_number, track.disc_number, track.grouping,
                                      lambda field, reason: library.note_loss(field, reason, ident)))
        if track.my_tags:
            library.note_loss('my_tags', 'rekordbox XML has no My Tag field', ident)
        library.note_loss('gain', 'Cloud9Music does not carry gain', ident)
        if canonical_date(track.source_added):
            attrs['DateAdded'] = track.source_added
        if canonical_date(track.last_played):
            attrs['LastPlayed'] = track.last_played
        if isinstance(track.rating, (int, float)) and math.isfinite(track.rating):
            attrs['Rating'] = str(round(min(1, max(0, track.rating)) * 255))
        attrs.update(TrackID=xml_id, Size=str(info.st_size),
                     Location=path.as_uri().replace('file:///', 'file://localhost/', 1))
        entry = ET.SubElement(collection, 'TRACK', attrs)
        if track.grid or track.beats:
            try:
                payload = base64.b64decode(track.grid, validate=True) if track.grid else beatgrid(track.beats)
                scratch = ET.Element('TRACK')
                append_grid(scratch, payload)
                entry.extend(scratch)
            except (SyncError, ValueError, TypeError, struct.error) as exc:
                warn('grid_read', grid_problem(f'{path.name}: {exc}'), ident)
        used_slots = set()
        for cue in track.cues:
            try:
                if not math.isfinite(cue.start) or cue.start < 0 or not math.isfinite(cue.end):
                    raise ValueError('Invalid cue time')
                loop = cue.end >= 0
                if loop and cue.end <= cue.start:
                    raise ValueError('Loop end must follow its start')
                slot = cue.slot
                if slot is not None and (type(slot) is not int or slot not in range(16) or slot in used_slots):
                    warn('cue_mapping',
                         f'{path.name}: invalid or duplicate hot cue slot retained as a memory cue.', ident)
                    slot = None
                if slot is not None:
                    used_slots.add(slot)
                attrs = {'Type': '4' if loop else '0', 'Start': str(cue.start / 1000),
                         'Num': str(slot if slot is not None else -1), 'Name': clean(cue.label)}
                if loop:
                    attrs['End'] = str(cue.end / 1000)
                if len(cue.color) != 3 or any(type(c) is not int or c not in range(256) for c in cue.color):
                    raise ValueError('Invalid cue color')
                attrs.update(zip(('Red', 'Green', 'Blue'), map(str, cue.color)))
                ET.SubElement(entry, 'POSITION_MARK', attrs)
                if cue.active:
                    warn('cue_mapping',
                         f'{path.name}: automatic loop activation is not represented in rekordbox XML.', ident)
            except (TypeError, ValueError) as exc:
                warn('cue_mapping', f'{path.name}: {exc}', ident)
        if file_stamp(path) != stamp:
            raise SyncError(f'Music changed during export preview: {path}')
        return xml_id

    for ident in library.tracks:
        include(ident)
    by_id = {p.id: p for p in library.playlists}
    if len(by_id) != len(library.playlists):
        raise SyncError('Playlist IDs are duplicated')
    children = defaultdict(list)
    for playlist in library.playlists:
        ancestors, parent = {playlist.id}, playlist.parent
        while parent in by_id:
            if parent in ancestors:
                raise SyncError('Playlist hierarchy contains a cycle')
            ancestors.add(parent)
            parent = by_id[parent].parent
        children[playlist.parent if playlist.parent in by_id else 'root'].append(playlist)

    def unique_name(value, used):
        name = clean(value) or 'Untitled'
        candidate, suffix = name, 2
        while candidate.casefold() in used:
            candidate = f'{name} ({suffix})'
            suffix += 1
        used.add(candidate.casefold())
        return candidate

    def append_playlist(parent, name, members):
        item = ET.SubElement(parent, 'NODE', Type='1', Name=name, Entries=str(len(members)), KeyType='0')
        for ident in members:
            ET.SubElement(item, 'TRACK', Key=ident)
        return item

    def walk(parent, parent_id):
        used = {'all tracks'} if parent is destination else set()
        for playlist in sorted(children[parent_id], key=lambda p: (p.order, p.id)):
            check_cancel()
            name = unique_name(playlist.name, used)
            members = [include(ident) for ident in playlist.tracks]
            transferred = [ident for ident in members if ident is not None]
            folder = playlist.folder or bool(children[playlist.id])
            item = ET.SubElement(parent, 'NODE', Type='0', Name=name) if folder else parent
            own = append_playlist(item, name, transferred) if members or not folder else None
            if playlist.smart:
                warn('smart_snapshot', f'“{playlist.name}” exported as a static playlist snapshot.', playlist.id)
            if folder:
                walk(item, playlist.id)
                if own is not None:
                    others = {node.get('Name').casefold() for node in item if node is not own}
                    own.set('Name', unique_name(name, others))
                item.set('Count', str(len(item)))
            crates.append({'id': playlist.id, 'parent': parent_id, 'name': name, 'folder': folder,
                           'tracks': len(members), 'transferred': len(transferred), 'skipped': members.count(None),
                           **({'own_playlist_name': own.get('Name')} if folder and own is not None else {})})
    walk(destination, 'root')
    transferred = list(dict.fromkeys(ident for ident in identifiers.values() if ident is not None))
    append_playlist(destination, 'All Tracks', transferred)
    crates.append({'id': '__all_tracks__', 'parent': 'root', 'name': 'All Tracks', 'folder': False,
                   'tracks': len(transferred) + len(omitted), 'transferred': len(transferred), 'skipped': len(omitted)})
    destination.set('Count', str(len(destination)))
    collection.set('Entries', str(len(collection)))
    choices = library.choices or [{'id': p.id, 'parent': p.parent if p.parent in by_id else 'root', 'name': p.name,
                'folder': p.folder or bool(children[p.id])} for p in library.playlists if p.id != '__tracks__']
    return (ET.tostring(xml, encoding='utf-8', xml_declaration=True), title, crates, warnings, media, len(omitted),
            choices)
